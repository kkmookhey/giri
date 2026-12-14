"""Deterministic span recognizers. Offsets always index the original Unicode string."""

import re
from dataclasses import dataclass
from urllib.parse import unquote

from ..model import Reject

TOKEN = re.compile(r"\[([A-Z]+)_(\d{3,})(?::(internal|external))?\]")
MAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]+@[\w-]+(?:\.[\w-]+)+(?![\w-])", re.I)
PHONE = re.compile(
    r"(?<![\w.+])(?:(?:\+?91[ -]?)?[6-9](?:[ -]?\d){9}|\+\d{1,3}(?:[ ()-]*\d){8,12})(?!\w)"
)
GOV = re.compile(r"(?<!\w)(?:[a-z]{5}\d{4}[a-z]|[a-z](?:[a-z]{2})?\d{7})(?!\w)", re.I)
SSN = re.compile(r"(?<!\w)(\d{3})-(\d{2})-(\d{4})(?!\w)")
AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}(?:[ -]?\d{4}){2}(?!\d)")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b", re.I)
UPI = re.compile(
    r"[\w.+-]+@(?:ok(?:sbi|axis|icici|hdfcbank)|ybl|paytm|ibl|upi|axl|apl|ptaxis|sbi|icici|axisbank|hdfcbank)(?![\w.-])",
    re.I,
)
CREDENTIALS = re.compile(r"\b[\w+.-]+://(?P<user>[^/@\s:?#]+)(?::(?P<secret>[^/@\s?#]+))?@")
QUERY = re.compile(
    r"(?i)[?&](?:access_?token|token|auth|api[_-]?key|secret|sig(?:nature)?|pass(?:word)?)=([^&\s#]+)"
)
BIRTH = re.compile(
    r"(?i)\b(?:d\.?o\.?b\.?|date[ _-]*of[ _-]*birth|born)(?:\s+on)?[\"' :=\t-]*(\d{1,4}[ ./-](?:\d{1,2}|[a-z]{3,9})[ ./-]\d{1,4})"
)
PERSON = re.compile(
    r"(?im)^[ \t>]*(?:author|owner|approver|prepared by|approved by|full name|customer|employee name)[ \t]*[:=][ \t]*([^\n,;<>]+)"
)
LOGIN = re.compile(r"(?i)\b(?:user(?:name)?|login|user[_ -]id)[\"' \t]*[:=][\"' \t]*([\w.\\-]+)")
SECRET_KEY = r"(?:pass(?:word|wd|phrase|word[_ -]?hash)?|pwd|api[_ -]?(?:key|token)|(?:access|refresh|auth|bearer|session|id)[_ -]?token|token|secret(?:[_ -]?key)?|client[_ -]?secret|community(?:[_ -]?string)?|pre[_ -]?shared[_ -]?key|psk|connection[_ -]?string|private[_ -]?key|authorization|hash|aws_secret_access_key)"
ASSIGN = re.compile(
    r"(?i)(?<![\w?&-])" + SECRET_KEY + r"""["' \t]*[:=][ \t]*("(?:[^"\\]|\\.)*"|'[^']*'|[^\r\n]+)"""
)
PEM = re.compile(r"-----BEGIN ([A-Z0-9 ]*PRIVATE KEY)-----[\s\S]+?-----END \1-----")
BANK = re.compile(
    r"(?i)\b(?:bank[_ -]?(?:account|a/c)|account[_ -]?(?:number|no\.?)|iban|acct)[\"' :=\t-]+([A-Z0-9][A-Z0-9-]{5,33})"
)
CARD_LABEL = re.compile(
    r"""(?i)\b(?:cvv2?|cvc2?|cid|card[ _-]?security[ _-]?code|pin[ _-]?block|track[ _-]?(?:[12]|data))\b["' :=\t-]+\S"""
)
CARD_DIGITS = re.compile(r"(?<!\d)(?=((?:\d[ \t\n-]?){12,18}\d)(?!\d))")
PENDING = re.compile(
    r"""(?ix)\b(?:emirates[ _-]?id|saudi[ _-]?(?:national[ _-]?)?id|iqama)\b|(?<!\d)7[8]4(?:[ -]?\d){12}(?!\d)|(?<![\w.])[12]\d{9}(?!\w)"""
)


@dataclass(frozen=True, order=True)
class Span:
    start: int
    end: int
    kind: str
    step: str = "rules"


def digits(value):
    return "".join(c for c in value if c.isdecimal())


def card(value):
    numbers = [int(c) for c in reversed(digits(value))]
    return (
        13 <= len(numbers) <= 19
        and sum(n if i % 2 == 0 else (n * 2 - 9 if n > 4 else n * 2) for i, n in enumerate(numbers))
        % 10
        == 0
    )


def check_cards(text):
    # The numeric tail of a verified alphanumeric IBAN is part of the bank ID.
    text = IBAN.sub(lambda m: " " if valid_iban(m[0]) else m[0], text)
    # A run of decimal nibbles inside a fixed-width hex digest is not a card field.
    text = re.sub(
        r"(?im)\b[\w-]*hash[ \t]*[:=][ \t]*(?=[a-f0-9]*[a-f])(?:[a-f0-9]{32}|[a-f0-9]{40}|[a-f0-9]{64}|[a-f0-9]{96}|[a-f0-9]{128})(?=\s|$)",
        "",
        text,
    )
    if (
        CARD_LABEL.search(text)
        or re.search(r"(?:%B|;)\d{13,19}[\^=]", text)
        or any(
            card(m[1][:end])
            for m in CARD_DIGITS.finditer(text)
            for end in range(13, len(m[1]) + 1)
            if m[1][end - 1].isdecimal() and (end == len(m[1]) or not m[1][end].isdecimal())
        )
    ):
        raise Reject("card_number", 3)


def verhoeff(value):
    # Dihedral group D5, represented as rotation plus a reflection bit.
    permutation = (1, 5, 7, 6, 2, 8, 3, 0, 9, 4)
    state = 0
    for index, d in enumerate(reversed(digits(value))):
        n = int(d)
        for _ in range(index % 8):
            n = permutation[n]
        state = (state + (-n if state >= 5 else n)) % 5 + 5 * ((state >= 5) ^ (n >= 5))
    return state == 0


def valid_iban(value):
    raw = value.upper().replace(" ", "")
    return int("".join(c if c.isdigit() else str(ord(c) - 55) for c in raw[4:] + raw[:4])) % 97 == 1


def merge(spans):
    """Overlapping observations form a union. Later findings can never shrink it."""
    result = []
    for s in sorted(spans, key=lambda x: (x.start, -x.end)):
        if result and s.start < result[-1].end:
            prev = result[-1]
            if s.end > prev.end:
                result[-1] = Span(
                    prev.start, s.end, "SECRET" if "SECRET" in (s.kind, prev.kind) else prev.kind
                )
        else:
            result.append(s)
    return result


def fields(document):
    """Pass explicit labels to fixed rules without inferring a column or person."""
    headings = {}
    for block in document.blocks:
        key = (block.table, block.source.column)
        if block.table and block.source.row == 1:
            headings[key] = block.text.strip()
            yield ""
        else:
            yield headings.get(key, "")


def detect(text, config, header="", *, structured=False):
    if header and text.strip():
        check_cards(text)
        check_cards(header + "=" + text)
        if re.fullmatch(SECRET_KEY, header, re.I):
            return [Span(0, len(text), "SECRET")]
        if re.fullmatch(r"(?i)dob|date[ _-]*of[ _-]*birth", header):
            return [Span(0, len(text), "DOB")]
        if not structured and re.fullmatch(
            r"(?i)(?:full |employee |staff |customer )?name|salary|home address|staff id|employee id|medical|login|username",
            header,
        ):
            raise Reject("unsupported_type", 3)
    check_cards(text)
    if TOKEN.search(text):
        raise Reject("leak_scan_failed", 8)
    if PENDING.search(text):
        raise Reject("unsupported_type", 3)
    found = []

    def add(m, kind, group=0):
        found.append(Span(*m.span(group), kind))

    for m in PEM.finditer(text):
        start = m.start() + m[0].index("-----", 5) + 5
        end = m.start() + m[0].rindex("-----END")
        payload = text[start:end].strip()
        if not payload:
            raise Reject()
        start = text.index(payload, start, end)
        found.append(Span(start, start + len(payload), "SECRET"))
    if "PRIVATE KEY-----" in PEM.sub("", text):
        raise Reject()
    for m in ASSIGN.finditer(text):
        a, b = m.span(1)
        if m[1].startswith(("'", '"')):
            if len(m[1]) == 1 or m[1][-1] != m[1][0]:
                raise Reject()
            a += 1
            b -= 1
        if b > a:
            found.append(Span(a, b, "SECRET"))
    credentials = list(CREDENTIALS.finditer(text))
    for m in credentials:
        add(m, "USER", "user")
        if m["secret"]:
            add(m, "SECRET", "secret")
    for m in QUERY.finditer(text):
        add(m, "SECRET", 1)
    for m in MAIL.finditer(text):
        if any(u.start() <= m.start() < u.end() for u in credentials):
            continue
        if m[0].lower() not in config.get("mailbox_allowlist", ()):
            add(m, "EMAIL")
    for m in re.finditer(r"(?i)(?<![^\s/?&=#])[^\s/?&=#]+%40[\w.-]+", text):
        if MAIL.fullmatch(unquote(m[0])):
            add(m, "EMAIL")
    for m in PHONE.finditer(text):
        if digits(m[0]) not in {digits(v) for v in config.get("phone_allowlist", ())}:
            add(m, "PHONE")
    for pattern, kind, group in (
        (UPI, "ACCT", 0),
        (BANK, "ACCT", 1),
        (BIRTH, "DOB", 1),
        (GOV, "GOVID", 0),
    ):
        for m in pattern.finditer(text):
            # A delimited ticket ID can have a passport-shaped suffix. Only
            # recognize an intact, explicitly labelled machine reference.
            if (
                pattern is GOV
                and structured
                and re.fullmatch(
                    r"(?i)[ \t]*(?:reference|change|incident|case|ticket|finding|control|requirement)(?:[ _-]*(?:id|no))?[:= \t]+[A-Z]{2,12}-",
                    text[text.rfind("\n", 0, m.start()) + 1 : m.start()],
                )
                and len(m[0]) == 8
            ):
                continue
            add(m, kind, group)
    for m in SSN.finditer(text):
        if 0 < int(m[1]) < 9 * 100 and int(m[1]) != 6 * 111 and int(m[2]) and int(m[3]):
            add(m, "GOVID")
    for m in AADHAAR.finditer(text):
        if verhoeff(m[0]):
            add(m, "GOVID")
    for m in IBAN.finditer(text):
        if valid_iban(m[0]):
            add(m, "ACCT")
    for m in LOGIN.finditer(text):
        if m[1].lower() not in {
            "root",
            "system",
            "administrator",
            "nobody",
            *config.get("service_accounts", ()),
        }:
            add(m, "USER", 1)
    for header_line in re.finditer(r"(?im)^(?:from|to|cc|bcc|reply-to):[ \t]*(.+)$", text):
        for display in re.finditer(
            r'(?:^|,)[ \t]*("[^"]+"|[^,<@]+?)[ \t]*<[^<>]+>', header_line[1]
        ):
            a, b = display.span(1)
            found.append(Span(header_line.start(1) + a, header_line.start(1) + b, "PERSON"))
    for m in PERSON.finditer(text):
        if "@" in m[1]:
            continue
        a, b = m.span(1)
        if len(m[1].split()) == 1:
            more = re.match(r"\n[^\W\d_][\w.'’-]*(?=\n|$)", text[b:])
            if more:
                b += len(more[0])
        found.append(Span(a, b, "PERSON"))
    return merge(found)
