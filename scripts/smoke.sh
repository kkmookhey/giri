#!/bin/sh
# Exercise the real launcher, exit codes and on-disk artifacts with disposable synthetic input.
set -eu
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/in"
printf '%s\n' 'engagement_id: eng-demo' 'synthetic: true' 'domains_internal: [office.invalid]' > "$tmp/policy.yaml"
"$PYTHON" -IS -c 'import os,sys;sys.stdout.buffer.write(os.urandom(32))' > "$tmp/key"
printf '%s\n' 'Contact: sample@office.invalid' 'Host: edge.invalid' 'password=fictional-value' > "$tmp/in/note.conf"
process() {
    ./scrub run --config "$tmp/policy.yaml" --engagement eng-demo --key-file "$tmp/key" \
        --in "$tmp/in" --out "$tmp/out"
}
process
cp "$tmp"/out/clean/eng-demo/*/*.md "$tmp/first"
grep -q 'EMAIL_.*:internal' "$tmp/first"
grep -q 'edge.invalid' "$tmp/first"
grep -q 'SECRET_' "$tmp/first"
printf '%s\n' 'CVV=321' > "$tmp/in/payment.txt"
status=0
process || status=$?
test "$status" -eq 2
cmp "$tmp/first" "$tmp"/out/clean/eng-demo/*/*.md
grep -q '"reason": "card_number"' "$tmp"/out/quarantine/eng-demo/*/record.json
if grep -Erq 'fictional-value|sample@office\.invalid|CVV=321' "$tmp/out"; then
    exit 1
fi
echo 'CLI smoke test PASS'
printf '%s\n' 'name_list_files: [people.csv]' >> "$tmp/policy.yaml"
printf '%s\n' 'Display Name,Login,Email,Staff ID' 'Sample Finch,finch,sample@office.invalid,E-90' > "$tmp/in/people.csv"
printf '%s\n' 'S. Finch approved this change.' > "$tmp/in/review.txt"
status=0
process || status=$?
test "$status" -eq 2
"$PYTHON" -IS - "$tmp/out" <<'PY'
import re,sys
from pathlib import Path
text="\n".join(f.read_text() for f in (Path(sys.argv[1])/"clean").rglob("*.md"))
tokens=re.findall(r"\[([A-Z]+)_(\d{3,})",text)
links=[n for k,n in tokens if k in {"PERSON","USER","EMAIL","EMPID"}]
if len(links)!=6 or len(set(links))!=1 or "Finch" in text:
    raise SystemExit("identity smoke test failed")
print("Cross-file identity smoke test PASS")
PY
printf '%s\n' 'The audit was performed by Maya Bennett in November.' > "$tmp/in/audit.txt"
printf '%s\n' 'Ticket,Notes' 'CR-68,The audit was performed by Maya Bennett in November.' > "$tmp/in/ticket.csv"
status=0
process || status=$?
test "$status" -eq 2
"$PYTHON" -IS - "$tmp/out" <<'PY'
import json,re,sys
from pathlib import Path
hits=[]
for path in (Path(sys.argv[1])/"clean").rglob("*.md"):
    content=path.read_text()
    if "Maya" in content or "Bennett" in content:
        raise SystemExit("name exposed")
    if "November" in content:
        manifest=json.loads(path.with_name("manifest.json").read_bytes())
        tokens=re.findall(r"The audit was performed by (\[PERSON_\d+\]) in November\.",content)
        if len(tokens)!=1 or manifest["counts_by_step"].get("ner")!=1:
            raise SystemExit("expected model detection")
        hits.extend(tokens)
if len(hits)!=2 or len(set(hits))!=1:
    raise SystemExit("name linkage failure")
print("Text and table NER smoke test PASS")
PY
mkdir "$tmp/images"
cp tests/fixtures/print.jpg tests/fixtures/print.png "$tmp/images/"
printf '%s\n' 'engagement_id: eng-print' 'synthetic: true' > "$tmp/print.yaml"
./scrub run --config "$tmp/print.yaml" --engagement eng-print --key-file "$tmp/key" \
    --in "$tmp/images" --out "$tmp/render"
"$PYTHON" -IS - "$tmp/render/clean" <<'PY'
import hashlib,json,re,sys
from pathlib import Path
notes=list(Path(sys.argv[1]).rglob("*.md"))
if len(notes)!=2:
    raise SystemExit("image count mismatch")
for note in notes:
    text=note.read_text()
    if not all(k in text for k in ("2026-10-12", "[PERSON_", "[EMAIL_", "](image-1.png)")):
        raise SystemExit("OCR text mismatch")
    if re.search(r"mira|collins|example\.org",text,re.I):
        raise SystemExit("OCR leak")
    png=note.with_name("image-1.png").read_bytes()
    manifest=json.loads(note.with_name("manifest.json").read_bytes())
    images=[o for o in manifest["outputs"] if o["kind"]=="image"]
    if len(images)!=1 or images[0]["sha256"]!=hashlib.sha256(png).hexdigest():
        raise SystemExit("image hash mismatch")
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or not manifest["leak_scan"]["passed"]:
        raise SystemExit("image verification failure")
print("PNG and JPEG OCR smoke test PASS")
PY
