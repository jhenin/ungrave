#!/usr/bin/env python3
"""Is a score read the same whatever the size of its pages? Converts the test PDFs enlarged or reduced, several at once, and
compares what the MusicXML says (`same_score.py`) with the one at their own size:

    .venv/bin/python scripts/rescale.py [NAME] [--by 0.5 0.7 1.5 2.5] [--as-is] [-v]

NAME: only the PDFs whose name contains it. The page's layout isn't compared. -v: the first differences.
--as-is: without bringing unusual sizes to the usual one (`vector.lay_out_score`), to find the distances in points that decide. The files are in
`tests/regress/sizes/` (gitignored). The exit status is 1 when a score differs."""
import argparse
import collections
import concurrent.futures
import os
import pathlib
import re
import signal
import sys
import tempfile

os.environ['UNGRAVE_DATA'] = ''  # (the user's glyph data: neither read nor learned)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import regress  # noqa: E402
from same_score import differences  # noqa: E402

OUT = regress.OUT / "sizes"
SIZES = (0.5, 0.7, 1.5, 2.5)
MAX_LINES = 12
MAX_SECONDS = 60  # for a conversion: a misread page may make a search endless


def convert(pdf, size, out):
    """Converts a PDF at `size` times its own into `out`, without the lengths on the page (rounded). Returns the error, or None."""
    import pymupdf
    import ungrave
    from ungrave.extract import resize

    def late(*_):
        raise TimeoutError
    signal.signal(signal.SIGALRM, late)
    signal.alarm(MAX_SECONDS)
    with tempfile.TemporaryDirectory() as d:
        src = pathlib.Path(d) / pdf.name
        try:
            doc = pymupdf.open(pdf)
            (resize(doc, size) if size != 1 else doc).save(src)
            ungrave.convert(str(src), str(out), overwrite=True)
            xml = re.sub(r'<(page-layout|system-layout|defaults)\b.*?</\1>', '', out.read_text(encoding='utf-8'), flags=re.S)
            out.write_text(re.sub(r' font-size="[^"]*"', '', xml), encoding='utf-8')
        except Exception as e:
            return f"ERROR {type(e).__name__}"
        finally:
            signal.alarm(0)


def compare(pdf, name, sizes, as_is=False):
    """{size: [difference] with the score at its own size} of a PDF."""
    if as_is:
        from ungrave import vector
        vector.NORMAL_SIZES = 0, float('inf')
    OUT.mkdir(parents=True, exist_ok=True)
    files = {s: OUT / f"{name}@{s:g}.musicxml" for s in (1, *sizes)}
    errors = {s: convert(pdf, s, f) for s, f in files.items()}
    if errors[1]:
        return {s: [] if errors[s] == errors[1] else [errors[s] or "converted at this size only"] for s in sizes}
    return {s: [errors[s]] if errors[s] else differences(files[1], files[s]) for s in sizes}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('name', nargs='?', default='')
    ap.add_argument('--by', type=float, nargs='+', default=SIZES)
    ap.add_argument('--as-is', action='store_true')
    ap.add_argument('-v', action='store_true')
    a = ap.parse_args()
    pdfs = {n: p for n, p in regress.pdfs().items() if a.name.lower() in n.lower()}
    changed = collections.Counter()
    with concurrent.futures.ProcessPoolExecutor() as ex:
        for n, job in {n: ex.submit(compare, p, n, a.by, a.as_is) for n, p in pdfs.items()}.items():
            for s, d in job.result().items():
                if d:
                    changed[s] += 1
                    print(f"{n} x{s:g}: " + (d[0] if len(d) == 1 else f"{len(d)} differences"), flush=True)
                    for x in d[:MAX_LINES] if a.v else ():
                        print('    ' + x[:200])
    print(f"{len(pdfs)} scores; changed: " + ', '.join(f"{changed[s]} at x{s:g}" for s in a.by))
    return bool(changed)


if __name__ == '__main__':
    sys.exit(main())
