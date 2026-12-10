#!/bin/bash
# test_app.sh SITE OUTDIR [SCORES...]: converts each tests/SCORE.pdf with the web app of the built SITE
# (python web/build_site.py --out SITE) in headless Firefox; writes OUTDIR/SCORE.musicxml, .proof.pdf and
# SCORE.json (warnings, time). A fresh Firefox profile each time: a cold cache.
site=$1; out=$2; shift 2
here=$(cd "$(dirname "$0")" && pwd)
port=8767
mkdir -p "$out"
failed=0
for score in "$@"; do
  profile=$(mktemp -d)
  python3 "$here/spike/serve.py" $port --root "$site" --out "$out" &
  srv=$!
  sleep 0.5
  url="http://127.0.0.1:$port/app/?test=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$score")"
  firefox --headless --no-remote --profile "$profile" "$url" >/dev/null 2>&1 &
  ff=$!
  timeout 300 tail --pid=$srv -f /dev/null || echo "$score: timed out"
  kill $ff 2>/dev/null; wait $ff 2>/dev/null
  kill $srv 2>/dev/null; wait $srv 2>/dev/null
  [ -f "$out/app_result.json" ] && mv "$out/app_result.json" "$out/$score.json"
  rm -rf "$profile"
  python3 - "$out/$score.json" "$score" <<'EOF' || { echo "$score: failed"; failed=1; }
import json, sys
r = json.load(open(sys.argv[1]))
if r.get('error'):
    print(sys.argv[2] + ': ERROR', r['error'][:400], r.get('hint') or '')
    sys.exit(1)
else:
    print(f"{sys.argv[2]}: {r['seconds']:.2f} s, {len(r['warnings'])} warnings, {r['pages']} proof pages")
EOF
done
exit $failed
