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
