#!/usr/bin/env python3
"""Does a change to the reading change the scores' output? Converts every test PDF (`tests/`, `tests/private/`,
`tests/generated/out/`), several at once, and compares the MusicXML and the warnings with a saved baseline:

    .venv/bin/python scripts/regress.py --save        before a change: the baseline
    .venv/bin/python scripts/regress.py [-v] [NAME]   after it: the scores that differ (-v: the differences)

NAME: only the PDFs whose name contains it. The exit status is 1 when a score differs. The files are in `tests/regress/`
(gitignored): `base/` and `new/`, for a closer look (`scripts/render.py`, `scripts/compare.py`). Two versions of the output
are the same when only the date, ungrave's version or music21's random ids differ. A PDF that can't be converted has an
`ERROR` as its output: it is listed when it could be before, and counted."""
import argparse
import concurrent.futures
import difflib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

os.environ['UNGRAVE_DATA'] = ''  # (the user's glyph data: neither read nor learned)
ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
OUT = TESTS / "regress"
MAX_LINES = 40  # of a score's differences shown by -v


def pdfs():
    """{name of the output: PDF}, the folder in the name (two folders may hold PDFs of one name)."""
    out = {}
    for folder, prefix in ((TESTS, ''), (TESTS / "private", 'private-'), (TESTS / "generated" / "out", 'generated-')):
        for p in sorted(folder.glob("*.pdf")):
            if not p.name.endswith('.proof.pdf'):
                out[prefix + p.stem] = p
    return out


def masked(xml):
    xml = re.sub(r'\bP[0-9a-f]{32}\b', 'PID', xml)
    return re.sub(r'\s*<(encoding-date|software)>[^<]*</\1>', '', xml)


def run(name, pdf, folder):
    """Converts a PDF into `folder`: NAME.musicxml and NAME.log (its warnings, or the error)."""
    import ungrave
    xml = folder / f"{name}.musicxml"
    try:
        log = [str(w) for w in ungrave.convert(str(pdf), str(xml))]
        xml.write_text(masked(xml.read_text(encoding='utf-8')), encoding='utf-8')
    except Exception as e:
        xml.unlink(missing_ok=True)
        log = [f"ERROR {type(e).__name__}: {e}"]
    (folder / f"{name}.log").write_text('\n'.join(log) + '\n', encoding='utf-8')
    return name


def read(path):
    return path.read_text(encoding='utf-8').splitlines() if path.exists() else []


def diff(a, b):
    """The lines removed and added."""
    if a == b:
        return []
    return [x for x in difflib.unified_diff(a, b, lineterm='', n=0) if not x.startswith(('---', '+++', '@@'))]


def compare(name, base, new):
    """(what differs in a few words, the differing lines), or None."""
    if not (base / f"{name}.log").exists():
        return "not in the baseline", []
    old_log, new_log = read(base / f"{name}.log"), read(new / f"{name}.log")
    ok = [(d / f"{name}.musicxml").exists() for d in (base, new)]
    if ok == [True, False]:
        return "NOT CONVERTED any more", new_log
    if ok == [False, True]:
        return "converted now", []
    logs = diff(old_log, new_log)
    xmls = diff(read(base / f"{name}.musicxml"), read(new / f"{name}.musicxml"))
    if not logs and not xmls:
        return None
    what = []
    if xmls:
        what.append(f"MusicXML -{sum(x[0] == '-' for x in xmls)} +{sum(x[0] == '+' for x in xmls)} lines")
    if logs:
        what.append(f"warnings -{sum(x[0] == '-' for x in logs)} +{sum(x[0] == '+' for x in logs)}")
    return ', '.join(what), logs + xmls


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('name', nargs='?', default='', help="only the PDFs whose name contains this")
    ap.add_argument('--save', action='store_true', help="save the output as the baseline")
    ap.add_argument('-v', '--verbose', action='store_true', help="show the differences")
    ap.add_argument('-j', '--jobs', type=int, default=min(8, os.cpu_count() or 1), help="conversions at once")
    args = ap.parse_args()
    base, new = OUT / "base", OUT / "new"
    if args.save and args.name:
        ap.error("the baseline is of every score: --save takes no name")
    if not args.save and not base.exists():
        ap.error("no baseline yet: run with --save on the code before the change")
    todo = {n: p for n, p in pdfs().items() if args.name.lower() in n.lower()}
    if not todo:
        ap.error(f"no test PDF with {args.name!r} in its name")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    start = time.time()
    with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
        # (the largest first: one long conversion at the end would be waited for alone)
        jobs = [pool.submit(run, n, p, new) for n, p in sorted(todo.items(), key=lambda t: -t[1].stat().st_size)]
        for j in jobs:
            j.result()  # (a process that died is an error here, not an unchanged score)
    failed = sum(not (new / f"{n}.musicxml").exists() for n in todo)
    summary = f"{len(todo)} PDFs in {time.time() - start:.0f} s, {failed} of them not converted"
    if args.save:
        git = subprocess.run(['git', 'describe', '--always', '--dirty'], cwd=ROOT, capture_output=True, text=True).stdout
        (new / "VERSION").write_text(f"{git.strip()}, {time.strftime('%Y-%m-%d %H:%M')}\n", encoding='utf-8')
        shutil.rmtree(base, ignore_errors=True)
        new.rename(base)
        print(f"baseline saved: {summary}")
        return 0
    changed = 0
    for n in sorted(todo):
        res = compare(n, base, new)
        if res:
            changed += 1
            print(f"{n}: {res[0]}")
            if args.verbose:
                for x in res[1][:MAX_LINES]:
                    print("    " + x)
                if len(res[1]) > MAX_LINES:
                    print(f"    ... {len(res[1]) - MAX_LINES} more")
    gone = [] if args.name else sorted({p.stem for p in base.glob('*.log')} - set(todo))
    for n in gone:
        print(f"{n}: in the baseline, its PDF is gone")
    print(f"{changed or 'no'} score{'s' if changed != 1 else ''} changed since {' '.join(read(base / 'VERSION'))} ({summary})")
    return 1 if changed or gone else 0


if __name__ == "__main__":
    sys.exit(main())
