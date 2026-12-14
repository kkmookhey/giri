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
