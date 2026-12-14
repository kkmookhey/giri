"""Engagement-local identity graph and deterministic spreadsheet classification."""

import ipaddress
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote

from ..intake import extract
from ..model import Reject
from ..rules import Span, check_cards, detect, digits, fields

COLUMNS = {
    "PERSON": r"(?:(?:display|full|employee|customer|staff|first|last|given|family|user|person) )?name|owner|customer|assignee|approver|requester|employee|contact person",
    "USER": r"(?:user|account|login|network|domain) (?:name|id)|login|username|user|samaccountname|uid|user principal name",
    "EMAIL": r"(?:work |personal |business )?e ?mail(?: address)?|mail|upn",
    "EMPID": r"(?:employee|emp|staff|personnel|worker|badge) ?(?:id|no|number|code)",
    "DOB": r"dob|birth ?date|date of birth|born",
    "ADDR": r"(?:(?:residential|home|personal|mailing|postal|street) )?address|home|residence",
    "FIELD": r"(?:annual |monthly |base )?(?:salary|compensation|pay|wages)|(?:family|medical|health|dependent|spouse)(?: .+)?|diagnosis|next of kin",
    "PHONE": r"(?:home |work |personal )?(?:phone|telephone|mobile|cell|callback|tel)(?: number| no)?",
    "GOVID": r"pan|passport(?: no| number)?|voter id|aadhaar|ssn|government id",
    "ACCT": r"(?:bank )?account(?: no| number)?|iban|upi(?: id)?",
}
STRONG = ("EMAIL", "EMPID", "USER")
LINKABLE = (*STRONG, "PERSON", "DOB", "ADDR", "FIELD", "GOVID", "ACCT", "PHONE")
RANK = {"rules": 0, "structure": 1, "ner": 2, "reviewer": 3}
WORDS = re.compile(r"[^\W_]+", re.UNICODE)


def normalize(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def words(value):
    return tuple(WORDS.findall(normalize(value)))


def key(kind, value):
    if kind == "PERSON":
        parts = words(value)
        if parts and parts[0] in {"mr", "mrs", "ms", "dr", "prof", "miss"}:
            parts = parts[1:]
        value = " ".join(parts)
    elif kind == "PHONE":
        value = digits(value)
    elif kind == "EMAIL":
        value = normalize(unquote(value))
    elif kind in ("USER", "EMPID", "GOVID", "ACCT", "ADDR"):
        value = normalize(value)
    return kind, value


def classify(label):
    label = " ".join(words(label))
    for kind, pattern in COLUMNS.items():
        if re.fullmatch(pattern, label):
            return kind
    return None


def exempt(kind, text, config):
    if kind in {"USER", "PERSON", "EMPID"}:
        return normalize(text) in {
            "root",
            "nobody",
            "administrator",
            "system",
            *config.get("service_accounts", ()),
        }
    if kind == "EMAIL":
        return normalize(text) in config.get("mailbox_allowlist", ())
    if kind == "PHONE":
        return digits(text) in {digits(v) for v in config.get("phone_allowlist", ())}
    if kind == "ADDR":
        if text in config.get("site_addresses", ()):
            return True
        try:
            ipaddress.ip_interface(text)
            return True
        except ValueError:
            return False
    return False


def combine(spans):
    """Union every overlap. The highest-trust finding determines type and attribution."""
    result = []
    for span in sorted(spans, key=lambda s: (s.start, RANK[s.step], -s.end)):
        if not result or result[-1].end <= span.start:
            result.append(span)
        else:
            prior = result.pop()
            winner = min((prior, span), key=lambda s: RANK[s.step])
            result.append(Span(prior.start, max(prior.end, span.end), winner.kind, winner.step))
    return result


@dataclass(frozen=True, repr=False)
class Finding:
    span: Span
    anchor: tuple[str, str] | None


class Registry:
    """Strong identifiers link rows. Weak attributes never merge two people."""

    def __init__(self, config):
        self.config = config
        self.parent = {}
        self.claims = defaultdict(set)
        self.aliases = defaultdict(set)
        self.lengths = set()
        self.initials = defaultdict(set)
        self.pinned = set()
        self.ensemble = None
        self.ocr = False

    def restore(self, records):
        """Restore joins from an authenticated vault without treating it as a name list."""
        for entry in records.values():
            kind = entry.get("anchor_kind", next(iter(entry["tokens"])))
            if kind not in STRONG:
                continue
            anchor = (kind, entry["canonical"])
            self.pinned.add(anchor)
            self.parent[anchor] = anchor
            for typ, values in entry["values"].items():
                for value in values:
                    k = key(typ, value)
                    if typ in STRONG:
                        if k in self.parent and self.root(k) != anchor:
                            raise ValueError("conflicting stored identity")
                        self.parent[k] = anchor
                    self.claims[k].add(anchor)

    def root(self, k):
        while k in self.parent and self.parent[k] != k:
            self.parent[k] = self.parent[self.parent[k]]
            k = self.parent[k]
        return k

    def priority(self, k):
        return (STRONG.index(k[0]) if k[0] in STRONG else len(STRONG), k)

    def observe(self, group, listed=False):
        anchors = [k for k in group if k[0] in STRONG]
        if not anchors:
            if not listed or not any(k[0] == "PERSON" for k in group):
                return
            anchors = [next(k for k in group if k[0] == "PERSON")]
        roots = [self.root(k) for k in anchors]
        frozen = self.pinned.intersection(roots)
        if len(frozen) > 1:
            raise ValueError("historical identities cannot be merged")
        anchor = next(iter(frozen)) if frozen else min(roots, key=self.priority)
        for k in roots:
            self.parent[k] = anchor
        for k in group:
            self.claims[k].add(anchor)
            if k[0] == "PERSON":
                parts = words(k[1])
                if len(parts) >= 2:
                    self.initials[parts[0][0], parts[-1]].add(anchor)
            if listed and k[0] in {"PERSON", "USER", "EMPID"}:
                forms = [words(k[1])]
                if k[0] == "PERSON" and len(forms[0]) >= 2:
                    name = forms[0]
                    forms.extend(
                        [(name[0][0], name[-1]), (name[-1], name[0][0]), (name[-1], name[0])]
                    )
                for form in forms:
                    if form:
                        self.aliases[form].add(k)
                        self.lengths.add(len(form))

    def matches(self, text):
        fields = list(WORDS.finditer(text))
        norm = [normalize(m[0]) for m in fields]
        for i, m in enumerate(fields):
            for length in sorted(self.lengths, reverse=True):
                if i + length > len(norm):
                    continue
                form = tuple(norm[i : i + length])
                choices = self.aliases.get(form)
                if not choices:
                    continue
                owners = {self.root(a) for k in choices for a in self.claims[k]}
                if len(owners) != 1 or len({k[0] for k in choices}) != 1:
                    raise Reject("convert_failed", 4)
                yield Span(
                    m.start(), fields[i + length - 1].end(), next(iter(choices))[0], "structure"
                )
                break

    def resolve(self, kind, value, context):
        k = key(kind, value)
        owners = {self.root(a) for a in self.claims.get(k, ())}
        if kind == "PERSON" and not owners:
            for alias in self.aliases.get(words(k[1]), ()):
                owners.update(self.root(a) for a in self.claims[alias])
        if kind == "PERSON" and not owners:
            parts = words(k[1])
            if len(parts) >= 2:
                candidates = self.initials.get((parts[0][0], parts[-1]), ())
                owners.update(self.root(a) for a in candidates)
        if context and kind in LINKABLE:
            if owners and context not in owners and kind in STRONG:
                raise Reject("convert_failed", 4)
            return context
        if len(owners) > 1:
            raise Reject("convert_failed", 4)
        return next(iter(owners), None)

    def inspect(self, doc, rule_fn, *, index=False):
        plans = []
        groups = defaultdict(list)
        for block, label in zip(doc.blocks, fields(doc), strict=True):
            text = block.text
            spans = rule_fn(text, self.config, label, structured=True)
            kind = classify(label) if label else None
            row = (block.table, block.source.row) if label else None
            if kind and text.strip() and not exempt(kind, text, self.config):
                if kind != "EMAIL" or "@" in text:
                    spans.append(Span(0, len(text), kind, "structure"))
                else:
                    raise Reject("convert_failed", 4)
            if not index and (not block.table or (label and not kind)):
                spans.extend(self.matches(text))
                if block.kind == "ocr":
                    # A spatially isolated complete field can be joined to a previously
                    # typed identity. This does not create free-text aliases.
                    for part in re.finditer(r"\S+(?: \S+)*", text):
                        k = key("PERSON", part[0])
                        if len(words(k[1])) >= 2 and self.claims.get(k):
                            spans.append(Span(*part.span(), "PERSON", "structure"))
            spans = combine(spans)
            entries = []
            for s in spans:
                value = text[s.start : s.end]
                group = row if kind and s.kind in LINKABLE else None
                if not block.table and s.kind in LINKABLE:
                    # Restrict contact linkage to explicit fields. Never link recipients or
                    # arbitrary email addresses simply because they share a document.
                    prefix = text[: s.start].split("\n")[-1].strip().casefold()
                    if prefix in {
                        "author:",
                        "contact:",
                        "phone:",
                        "dob:",
                        "upi:",
                        "mobile:",
                        "date of birth:",
                    }:
                        group = ("contact", block.source.page)
                if group is not None:
                    groups[group].append(key(s.kind, value))
                entries.append((s, group))
            plans.append(entries)
        # A single unambiguous contact card can be linked. Do not join multiple authors.
        for group, values in list(groups.items()):
            if group[0] == "contact" and (
                sum(k == "EMAIL" for k, _ in values) != 1
                or sum(k == "PERSON" for k, _ in values) > 1
            ):
                del groups[group]
        return plans, groups

    def analyze(self, doc, rule_fn=detect):
        plans, groups = self.inspect(doc, rule_fn)
        context = {}
        for group, values in groups.items():
            roots = {self.root(k) for k in values if k[0] in STRONG}
            if len(roots) > 1:
                raise Reject("convert_failed", 4)
            if roots:
                context[group] = next(iter(roots))
        base = [
            [
                Finding(s, self.resolve(s.kind, b.text[s.start : s.end], context.get(group)))
                for s, group in spans
            ]
            for b, spans in zip(doc.blocks, plans, strict=True)
        ]

        if self.ensemble is None:
            return base
        try:
            return self.ensemble.enrich(doc, self, base)
        except (Reject, TimeoutError):
            raise
        except Exception:
            raise Reject("model_error", 5) from None

    def prepare(self, items):
        requested = self.config.get("name_list_files", [])
        if any(PurePosixPath(p).is_absolute() or ".." in PurePosixPath(p).parts for p in requested):
            raise ValueError("invalid roster")
        names = {item.name for item in items}
        if not set(requested) <= names:
            raise ValueError("missing roster")
        for item in sorted(items, key=lambda f: (f.name not in requested, f.name)):
            if item.engagement != self.config["engagement_id"]:
                raise ValueError("engagement mismatch")
            listed = item.name in requested
            try:
                check_cards(item.name)
                doc = extract(PurePosixPath(item.name).suffix[1:].lower(), item.data)
                if doc.images:
                    raise Reject()
                _, groups = self.inspect(doc, detect, index=True)
                if listed and not any(
                    isinstance(k[0], int) and any(t == "PERSON" for t, _ in v)
                    for k, v in groups.items()
                ):
                    raise Reject()
            except Exception:
                if listed:
                    raise ValueError("unusable roster") from None
                # Per-file processing repeats validation and records the precise stop reason.
                continue
            for group in groups.values():
                self.observe(group, listed)
        # One row can include a login and an email. Two distinct staff IDs are ambiguous.
        ids = defaultdict(set)
        for k in self.parent:
            if k[0] == "EMPID":
                ids[self.root(k)].add(k)
        if any(len(v) > 1 for v in ids.values()):
            raise ValueError("conflicting identity anchors")
