#!/bin/bash
# run.sh OUTDIR PROFILE: serve, open the page in headless Firefox (PROFILE: its profile folder, made if
# missing: a new one = a cold cache), wait for the page to finish, stop Firefox.
out=$1; profile=$2; port=8765
shift 2
mkdir -p "$profile"
python3 serve.py $port --out "$out" "Schütz die mit Tränen" Blacking_Te_Deum "Zum_schluss,_op.65_no.15_Brahms" WerrecoreOCruxTutti Dowland_lachrimae_antiquae_Flow_my_tears_a_5 &
srv=$!
sleep 0.5
firefox --headless --no-remote --profile "$profile" "http://127.0.0.1:$port/index.html" >"$out.firefox.log" 2>&1 &
ff=$!
timeout 600 tail --pid=$srv -f /dev/null
kill $ff 2>/dev/null; wait $ff 2>/dev/null
kill $srv 2>/dev/null
