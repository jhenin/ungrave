"""The native conversions the web app must reproduce: python native_ref.py OUTDIR SCORES... converts each
tests/SCORE.pdf to OUTDIR/SCORE.musicxml as the web app does (no user data, breaks left out); compare with
`python web/spike/same.py OUTDIR APP_OUTDIR`."""
import os
import pathlib
import sys

os.environ['UNGRAVE_DATA'] = ''
import ungrave  # noqa: E402

tests = pathlib.Path(__file__).resolve().parent.parent / 'tests'
out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
for name in sys.argv[2:]:
    ungrave.convert(str(tests / f'{name}.pdf'), str(out / f'{name}.musicxml'), breaks=False, overwrite=True)
    print(name)
