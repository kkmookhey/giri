"""Two independent local taggers. Only validated additive spans cross this boundary."""

import re
from functools import cache

from ..model import Reject, digest
from ..rules import PEM, Span, digits, fields
from ..structure import Finding, classify, combine, exempt, normalize

ALLOWED = {"PERSON", "EMAIL", "PHONE", "SECRET", "ADDR", "USER", "EMPID", "ACCT"}
PRODUCTS = {
    "jenkins",
    "apache",
    "kerberos",
    "linux",
    "windows",
    "azure",
    "microsoft",
    "oracle",
    "openssl",
}
AUDIT_COLUMNS = re.compile(
    r"(?i)(?:role|job title|department|status|permission|severity|host(?:name)?|ip(?: address)?|version|last logon|last login|joined|left|disabled at|change(?: id)?|ticket(?: id)?|asset|payment|finding id|port|subnet)"
)


FIELD = re.compile(r"^[ \t]*([\w -]+?)\s*[:=]\s*")
DATE = re.compile(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?:[T ]\d\d:\d\d.*)?")
MACHINE = re.compile(
    r"(?i)(?:\d+(?:\.\d+){1,4}(?:/\d+)?|[\w-]+(?:\.[\w-]+)+|\d{0,6}[*x•]{2,}\d{0,4})"
)
REFERENCE = re.compile(
    r"(?i)(?:ticket|reference|case|change|finding|control|requirement|issue|incident)(?: (?:id|no|number))?"
)


def accepted(text, span, config):
    """Interpret candidate labels in their source field before merging either tagger."""
    value = text[span.start : span.end].strip()
    kind = span.kind
    if not value or exempt(kind, value, config) or normalize(value) in PRODUCTS:
        return False
    if normalize(value) in config.get("service_accounts", ()):
        return False
    # Only exempt a candidate inside the actual occurrence of a permitted site.
    for site in config.get("site_addresses", ()):
        left = max(0, span.end - len(site))
        if text.find(site, left, span.start + len(site)) >= 0:
            return False
    start = text.rfind("\n", 0, span.start) + 1
    end = text.find("\n", span.end)
    line = text[start : end if end != -1 else len(text)]
    if re.fullmatch(r"(?i)[ \t]*(?:\d[ -]?){0,6}(?:[x*•][ -]?){2,}\d{1,4}[ \t]*", line):
        return False
    columns = re.split(r"[ \t]{2,}", line.strip(), maxsplit=1)
    if len(columns) == 2:
        key, body = columns
        if re.fullmatch(r"[\w-]+", body) and REFERENCE.fullmatch(key):
            return False
        if key.casefold() in {
            "host",
            "hostname",
            "ip",
            "network",
            "version",
            "subnet",
            "ip address",
        } and MACHINE.fullmatch(body):
            return False
    header = FIELD.match(line)
    label = normalize(header[1]).replace("_", " ") if header else ""
    body = line[header.end() :].strip() if header else line.strip()
    if DATE.fullmatch(body) or DATE.fullmatch(value):
        return False
    if REFERENCE.fullmatch(label) and re.fullmatch(r"[\w./-]+", body):
        return False
    if label in {
        "host",
        "hostname",
        "version",
        "network",
        "address",
        "ip",
        "ip address",
        "payment",
        "subnet",
    } and MACHINE.fullmatch(body):
        return False
    if kind == "EMAIL":
        return "@" in value and "." in value.split("@")[-1]
    if kind == "PHONE":
        return re.fullmatch(r"[+()\d .-]+", value) and len(digits(value)) >= 7
    if kind in {"ACCT", "EMPID"}:
        context = (
            r"account|bank|iban|acct|upi"
            if kind == "ACCT"
            else r"emp(?:loyee)?|staff|badge|personnel|worker"
        )
        return bool(re.search(rf"(?i)\b(?:{context})\b", line.replace("_", " ")))
    if kind == "PERSON":
        return any(c.isalpha() for c in value)
    return True


def uncovered(text, original):
    """Keep source coordinates and newlines, hiding already classified spans from taggers."""
    parts = []
    at = 0
    for finding in original:
        s = finding.span
        parts.extend((text[at : s.start], re.sub(r"[^\n]", " ", text[s.start : s.end])))
        at = s.end

    def blank(match):
        return re.sub(r"[^\n]", " ", match[0])

    # A PEM payload and the userinfo of URLs were processed by the rules.
    # Remove the delimiters as well, or taggers can group unrelated settings
    # into a single secret. Preserve every offset, including line breaks.
    exposed = "".join(parts) + text[at:]
    for match in PEM.finditer(text):
        exposed = exposed[: match.start()] + blank(match) + exposed[match.end() :]
    return re.sub(
        r"(?i)\b[\w+.-]+://(?: +(?:: +)?@)?[\w.-]+(?::\d+)?(?:/[^\s?#]*)?", blank, exposed
    )


@cache
def load_models():
    from .models import GLiNER, PrivacyFilter

    return PrivacyFilter(), GLiNER()


class Ensemble:
    def __init__(self, models=None):
        self.models = models
        self.seen = {}
        self.calls = 0

    def find(self, text):
        """Cache offsets by digest within one engagement batch only."""
        if not text.strip():
            return ()
        fingerprint = digest(text.encode())
        if fingerprint in self.seen:
            return self.seen[fingerprint]
        results = []
        try:
            if self.models is None:
                self.models = load_models()
            if len(self.models) != 2:
                raise ValueError()
            for model in self.models:
                hits = model.predict(text)
                self.calls += 1
                for span in hits:
                    if (
                        not isinstance(span, Span)
                        or type(span.start) is not int
                        or type(span.end) is not int
                        or span.step != "ner"
                        or span.kind not in ALLOWED
                        or not 0 <= span.start < span.end <= len(text)
                    ):
                        raise ValueError()
                    results.append(span)
        except TimeoutError:
            raise
        except Exception:
            raise Reject("model_error", 5) from None
        self.seen[fingerprint] = tuple(results)
        return tuple(results)

    def enrich(self, doc, registry, base):
        if self.models is None:
            self.models = load_models()
        output = []
        for block, label, original in zip(doc.blocks, fields(doc), base, strict=True):
            text = block.text
            # Typed data stays with the rules and column classifier. Both models see
            # the remaining narrative paragraphs, code, headings and free-text cells.
            if block.table and (
                not label
                or AUDIT_COLUMNS.fullmatch(label)
                or classify(label) not in {None, "PERSON"}
            ):
                output.append(original)
                continue
            if block.table and REFERENCE.fullmatch(label) and re.fullmatch(r"[\w./-]+", text):
                output.append(original)
                continue
            exposed = uncovered(text, original)
            candidates = [
                span for span in self.find(exposed) if accepted(text, span, registry.config)
            ]
            findings = []
            for s in combine([f.span for f in original] + candidates):
                anchors = {
                    f.anchor
                    for f in original
                    if f.anchor and f.span.start < s.end and s.start < f.span.end
                }
                if len(anchors) > 1:
                    raise Reject("model_error", 5)
                owner = next(iter(anchors), None)
                if owner is None:
                    owner = registry.resolve(s.kind, text[s.start : s.end], None)
                findings.append(Finding(s, owner))
            output.append(findings)
        return output
