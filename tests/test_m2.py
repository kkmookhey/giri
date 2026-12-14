"""Structure, identity, confidentiality and audit checks on independent synthetic batches."""

import io
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scrubber.interface import Evidence
from scrubber.pipeline import Pipeline
from scrubber.tokens import Vault
from testpack.formats import archive, workbook
from testpack.harness.scoring import TOKEN


class Engagement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = bytes(range(32))
        self.org = "eng-team"
        self.config = dict(
            engagement_id=self.org,
            synthetic=True,
            domains_internal=["org.invalid"],
            service_accounts=["svc_timer"],
            mailbox_allowlist=["alerts@org.invalid"],
            site_addresses=["Campus 11"],
            name_list_files=["team.xlsx"],
        )
        self.people = [
            [
                "Full name",
                "Username",
                "Work email",
                "Employee ID",
                "Address",
                "Joined",
                "Salary",
                "Hidden",
            ],
            [
                "Ana Vicente",
                "avic",
                "ana@org.invalid",
                "Z-902",
                "House 11",
                "2025-05-09",
                "900000",
                "private-field",
            ],
            [
                "svc_timer",
                "svc_timer",
                "alerts@org.invalid",
                "SYSTEM",
                "Campus 11",
                "2025-06-08",
                "",
                "private-field",
            ],
        ]
        self.roster = self.item(
            "team.xlsx", workbook(self.people, "secret history", "deleted comment")
        )
        self.note = self.item(
            "note.txt", b"A. Vicente checked the firewall.\nLogin: avic\nAddress ana@org.invalid"
        )
        self.listing = self.item(
            "list.csv",
            b"Staff ID,Display Name,Role,Last logon\nZ-902,ANA VICENTE,Auditor,2025-05-09\n",
        )

    def item(self, name, data):
        return Evidence(self.org, name, data)

    def run_batch(self, items, **overrides):
        pipe = Pipeline(self.root, {**self.config, **overrides}, self.key)
        pipe.prepare(items)
        return [pipe.run(item) for item in items]

    def test_multi_format_linkage_and_hidden_data(self):
        items = [self.note, self.listing, self.roster]
        results = self.run_batch(items)
        for r in results:
            self.assertIsNone(r.reason)
        text = "\n".join(r.text for r in results)
        self.assertEqual(len({int(n) for _, n, _ in TOKEN.findall(text)}), 1)
        self.assertEqual(
            {k for k, _, _ in TOKEN.findall(text)},
            {"PERSON", "USER", "EMAIL", "EMPID", "ADDR", "FIELD"},
        )
        for v in (
            "Vicente",
            "VICENTE",
            "avic",
            "Z-902",
            "ana@",
            "House 11",
            "900000",
            "private-field",
            "deleted comment",
            "secret history",
            "Hidden",
        ):
            self.assertNotIn(v, text)
        for v in (
            "2025-05-09",
            "Auditor",
            "Campus 11",
            "svc_timer",
            "alerts@org.invalid",
            "SYSTEM",
        ):
            self.assertIn(v, text)
        self.assertIn(":internal]", text)
        self.assertIn("structure", results[0].manifest["counts_by_step"])
        p = self.root / "vault" / self.org / "vault.db"
        self.assertNotIn(b"Vicente", p.read_bytes())
        entries = Vault(p, self.config, self.key).records
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(next(iter(entries.values()))["values"]["PERSON"]), 3)
        self.assertEqual(
            [r.text for r in results], [r.text for r in reversed(self.run_batch(items[::-1]))]
        )

    def test_no_roster_and_standalone_hr(self):
        (r,) = self.run_batch(
            [
                self.item(
                    "salary.csv", b"Name,Salary,Review date\nAlice Example,205621,2026-09-07\n"
                )
            ],
            name_list_files=[],
        )
        self.assertIsNone(r.reason)
        self.assertIn("[FIELD_", r.text)
        self.assertIn("[PERSON_", r.text)
        self.assertIn("2026-09-07", r.text)

    def test_ambiguous_initials_do_not_collapse_people(self):
        self.people.append(
            [
                "Arthur Vicente",
                "art",
                "a@org.invalid",
                "Z-904",
                "South",
                "2025-05-02",
                "220000",
                "xx",
            ]
        )
        roster = self.item("team.xlsx", workbook(self.people, "inactive", "note"))
        a, b = self.run_batch([roster, self.item("a.txt", b"A. Vicente approved it.")])
        self.assertIsNone(a.reason)
        self.assertEqual(len({n for k, n, _ in TOKEN.findall(a.text) if k == "PERSON"}), 2)
        self.assertIsNotNone(b.reason)
        self.assertFalse(b.text)

    def test_bad_roster_fails_before_any_release(self):
        for items in [
            [self.note],
            [self.item("team.xlsx", b"bad"), self.note],
            [self.item("team.xlsx", workbook(self.people, "4111111111111111", "ok")), self.note],
        ]:
            with self.assertRaises(ValueError):
                self.run_batch(items)
        self.assertFalse(list(self.root.rglob("*.md")))

    def test_xlsx_card_even_in_hidden_sheet_or_column(self):
        for index in [0, 1]:
            data = workbook(
                [["Who", "History"], ["Person", "4111 1111 1111 1111" if index else "none"]],
                "none" if index else "4111111111111111",
                "ok",
            )
            (r,) = self.run_batch([self.item("a.xlsx", data)], name_list_files=[])
            self.assertEqual(r.reason, "card_number")

    def test_shared_strings_and_formulas(self):
        with ZipFile(io.BytesIO(self.roster.data)) as z:
            files = {p: z.read(p) for p in z.namelist()}
        sheet = "xl/worksheets/sheet1.xml"
        files["xl/sharedStrings.xml"] = (
            b"<sst><si><r><t>Ana </t></r><r><t>Vicente</t></r></si></sst>"
        )
        files[sheet] = files[sheet].replace(
            b't="inlineStr"><is><t>Ana Vicente</t></is>', b't="s"><v>0</v>'
        )
        r, n = self.run_batch([self.item("team.xlsx", archive(files)), self.note])
        self.assertIsNone(r.reason)
        self.assertIn("[PERSON_", n.text)
        files[sheet] = files[sheet].replace(b"<v>0</v>", b"<f>1+1</f><v>0</v>")
        with self.assertRaises(ValueError):
            self.run_batch([self.item("team.xlsx", archive(files))])

    def test_missing_names_cannot_be_supplied_by_evidence_paths(self):
        with self.assertRaises(ValueError):
            self.run_batch([self.note, self.roster], name_list_files=["../team.xlsx"])

    def test_initial_and_full_name_in_contact_card(self):
        data = b"From: external@other.invalid\n\n> Owner: Anton Marais\nAuthor: A. Marais\nContact: external@other.invalid\nPhone: +917031459702"
        (r,) = self.run_batch([self.item("contact.eml", data)], name_list_files=[])
        self.assertIsNone(r.reason)
        self.assertEqual({k for k, _, _ in TOKEN.findall(r.text)}, {"PERSON", "EMAIL", "PHONE"})
        self.assertEqual(len({n for _, n, _ in TOKEN.findall(r.text)}), 1)

    def test_evaluator_catches_row_swap_and_overblocking(self):
        from scrubber.interface import Result
        from testpack.harness.structured import sheet_rows

        rows, valid = sheet_rows(
            self.listing,
            Result(text="| Staff ID | Display Name | Role | Last logon |\n|---|---|---|---|\n"),
        )
        self.assertFalse(valid)
        self.assertEqual(rows, [])

    def test_incremental_batch_reuses_encrypted_linkage(self):
        (first,) = self.run_batch([self.roster], name_list_files=[])
        (follow,) = self.run_batch([self.item("another.txt", b"Login: avic")], name_list_files=[])
        self.assertEqual(TOKEN.search(first.text)[2], TOKEN.search(follow.text)[2])
        conflict = self.item(
            "contradiction.csv", b"Employee ID,Login,Email\nQ-990,avic,other@org.invalid\n"
        )
        with self.assertRaises(ValueError):
            self.run_batch([conflict], name_list_files=[])

    def test_hidden_grid_delivery_and_physical_locations(self):
        from scrubber.intake import extract

        doc = extract("xlsx", self.roster.data)
        self.assertEqual(len(doc.relationships), 1)
        cells = [b for b in doc.blocks if b.kind == "cell"]
        self.assertEqual(len(cells), 21)
        self.assertEqual((cells[-1].source.line, cells[-1].source.column), (3, 7))
        self.assertTrue(all(b.text != "private-field" for b in cells))
