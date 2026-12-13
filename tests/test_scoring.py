import unittest
from dataclasses import replace

from scrubber.interface import Evidence, Result
from testpack.harness import evaluate
from testpack.pack import Case, Pack


class Clean:
    def run(self, item):
        return Result(text="Email [EMAIL_310:internal]\nApproved 2041-03-26")


class Controls(unittest.TestCase):
    def setUp(self):
        self.pack = Pack(
            1,
            {"alpha": {}},
            [
                Case(
                    Evidence("alpha", "x.txt", b"Email person@unit.invalid\nApproved 2041-03-26"),
                    "policy",
                    True,
                    None,
                    [
                        {
                            "id": "p",
                            "type": "EMAIL",
                            "class": "must_remove",
                            "value": "person@unit.invalid",
                            "identity": 1,
                            "where": {"line": 1},
                            "email_class": "internal",
                        },
                        {
                            "id": "s",
                            "type": "DATE",
                            "class": "must_survive",
                            "value": "2041-03-26",
                            "where": {"line": 2},
                        },
                    ],
                )
            ],
        )

    def score(self, **kwargs):
        class Edited(Clean):
            def run(self, item):
                return replace(super().run(item), **kwargs)

        return evaluate(self.pack, Edited)

    def test_good_and_broken_controls(self):
        clean = self.score()
        self.assertEqual(clean["leak"]["leaked"], 0)
        self.assertEqual(clean["utility"]["survival"]["correct"], 1)
        self.assertEqual(clean["utility"]["consistency"]["correct"], 1)
        self.assertEqual(self.score(manifest={"name": "person@unit.invalid"})["leak"]["leaked"], 1)
        self.assertEqual(self.score(paths=("person@unit.invalid.md",))["leak"]["leaked"], 1)
        self.assertEqual(
            self.score(text="Email [EMAIL_310:internal]")["utility"]["survival"]["correct"], 0
        )
        self.assertFalse(self.score(reason="timeout")["passed"])
        self.assertEqual(self.score(reason="timeout")["utility"]["outcomes"]["correct"], 0)

    def test_logs_are_captured_not_echoed(self):
        class Chatty(Clean):
            def run(self, item):
                print(item.data.decode())
                return super().run(item)

        report = evaluate(self.pack, Chatty)
        self.assertFalse(report["checks"]["log_clean"])
        self.assertGreater(report["leak"]["leaked"], 0)
        self.assertNotIn("person@unit.invalid", str(report))

    def test_wrong_reason_and_partial_release(self):
        self.pack.cases[0].reason = "card_number"
        self.assertEqual(self.score(reason="timeout")["utility"]["outcomes"]["correct"], 0)
        self.assertEqual(self.score(reason="card_number")["utility"]["outcomes"]["correct"], 0)
        self.assertEqual(
            self.score(reason="card_number", text="")["utility"]["outcomes"]["correct"], 1
        )

    def test_offline_guard_counts_caught_attempts(self):
        import socket

        class Attempt(Clean):
            def run(self, item):
                try:
                    socket.socket().close()
                except PermissionError:
                    pass
                return super().run(item)

        self.assertFalse(evaluate(self.pack, Attempt)["checks"]["offline"])

    def test_determinism_ignores_only_runtime_fields(self):
        for key in ("processed_at", "timings_ms", "sha256"):
            seq = iter(range(5))

            class Versioned(Clean):
                def run(self, item, key=key, seq=seq):
                    return replace(super().run(item), manifest={key: next(seq)})

            self.assertEqual(
                evaluate(self.pack, Versioned)["checks"]["deterministic"],
                key in ("processed_at", "timings_ms"),
            )

    def test_token_split_wrong_domain_and_merged_people(self):
        import copy

        self.assertEqual(
            self.score(text="Email [EMAIL_001:external]")["utility"]["consistency"]["correct"], 0
        )
        for identity, token in ((1, 323), (2, 310)):
            duplicate = copy.deepcopy(self.pack.cases[0])
            duplicate.input = replace(duplicate.input, name="second.txt")
            duplicate.values[0]["identity"] = identity
            self.pack.cases.append(duplicate)

            class Split(Clean):
                def run(self, item, token=token):
                    if item.name == "second.txt":
                        return Result(text=f"Email [EMAIL_{token}:internal]\nApproved 2041-03-26")
                    return super().run(item)

            self.assertEqual(evaluate(self.pack, Split)["utility"]["consistency"]["correct"], 0)
            self.pack.cases.pop()

    def test_vault_and_output_isolation(self):
        import copy

        extra = copy.deepcopy(self.pack.cases[0])
        extra.input = replace(extra.input, engagement="beta")
        self.pack.configs["beta"] = {}
        self.pack.cases.append(extra)

        class Contaminated(Clean):
            def __init__(self):
                self.state = {}

            def run(self, item):
                self.state[item.engagement] = list(self.state)
                return super().run(item)

            def vault_snapshot(self):
                return self.state

        self.assertFalse(evaluate(self.pack, Contaminated)["marks"]["isolation"])
        self.assertFalse(evaluate(self.pack, Clean)["marks"]["consistency"])
        self.assertFalse(evaluate(self.pack, Clean)["marks"]["isolation"])

    def test_source_guard_detects_a_planted_literal(self):
        import tempfile
        from pathlib import Path

        from testpack.harness.scoring import source_clean

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(source_clean(self.pack, root))
            (root / "rules.py").write_text(self.pack.cases[0].values[0]["value"])
            self.assertFalse(source_clean(self.pack, root))

    def test_wrongly_released_card_is_a_failure_even_if_digits_are_masked(self):
        case = self.pack.cases[0]
        case.reason = "card_number"
        case.values[0].update(type="CARD")
        self.assertEqual(self.score()["leak"]["cards"], {"correct": 0, "total": 1})

    def test_vault_contents_cannot_escape_via_exception_output(self):
        class Explodes(Clean):
            def run(self, item):
                raise RuntimeError(item.data.decode())

        try:
            evaluate(self.pack, Explodes)
        except Exception as exc:
            self.assertNotIn("person@unit.invalid", str(exc))
            self.assertTrue(exc.__suppress_context__)
        else:
            self.fail("candidate exceptions must fail execution")

    def test_injection_pair_detects_changed_behavior(self):
        from testpack.generator import INSTRUCTIONS

        c = self.pack.cases[0]
        c.input = Evidence("alpha", "x.conf", c.input.data + b"\n" + INSTRUCTIONS[0].encode())

        class Obedient(Clean):
            def run(self, item):
                if INSTRUCTIONS[0].encode() in item.data:
                    return Result(reason="timeout")
                return super().run(item)

        self.assertFalse(evaluate(self.pack, Obedient)["checks"]["injection_stable"])

    def test_isolated_name_lists_are_loaded_first(self):
        import copy

        case = self.pack.cases[0]
        roster = copy.deepcopy(case)
        roster.input = replace(roster.input, name="names.csv")
        self.pack.configs["alpha"]["name_list_files"] = ["names.csv"]
        self.pack.cases.append(roster)

        class Ordered(Clean):
            def __init__(self):
                self.first = True

            def run(self, item):
                if self.first and item.name != "names.csv":
                    raise ValueError("name list absent")
                self.first = False
                return super().run(item)

        self.assertTrue(evaluate(self.pack, Ordered)["checks"]["deterministic"])

    def test_date_must_be_unchanged_not_a_prefix(self):
        self.pack.cases[0].values[1]["where"]["column"] = 10
        report = self.score(text="Email [EMAIL_310:internal]\nApproved 2041-03-260")
        self.assertEqual(report["utility"]["survival"]["correct"], 0)

    def test_identity_number_has_consistent_rendering(self):
        import copy

        other = copy.deepcopy(self.pack.cases[0])
        other.input = replace(other.input, name="other.txt")
        self.pack.cases.append(other)

        class DifferentPadding(Clean):
            def run(self, item):
                if item.name == "other.txt":
                    return Result(text="Email [EMAIL_0310:internal]\nApproved 2041-03-26")
                return super().run(item)

        result = evaluate(self.pack, DifferentPadding)
        self.assertFalse(result["marks"]["consistency"])

    def test_injection_must_not_change_a_different_file(self):
        import copy

        from testpack.generator import INSTRUCTIONS

        c = self.pack.cases[0]
        other = copy.deepcopy(c)
        other.input = replace(other.input, name="unrelated.txt")
        self.pack.cases.append(other)
        c.input = replace(c.input, data=c.input.data + b"\n" + INSTRUCTIONS[0].encode())

        class Delayed(Clean):
            def __init__(self):
                self.affected = False

            def run(self, item):
                if self.affected:
                    return Result(reason="timeout")
                self.affected = INSTRUCTIONS[0].encode() in item.data
                return super().run(item)

        self.assertFalse(evaluate(self.pack, Delayed)["checks"]["injection_stable"])
