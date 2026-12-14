#!/usr/bin/env python3
"""What ungrave reads in the test scores, saved on disk: to look at it and count things in it without reading the PDFs again.

    .venv/bin/python scripts/readings.py [NAME]       a table of what was read in each score

and from Python (with `scripts/` on the path):

    import readings
    for name, r in readings.load('Victoria'):         # r: `ungrave.model.Reading`; '' or nothing: every score
        for system in r.systems:
            for staff in system: ...

A reading is made again by itself when the code of ungrave, or the PDF, has changed. The files are in `tests/readings/`
(gitignored): pickles, which run code when loaded: only ours. The functions made for one PDF are left out of them
(`decode` in a font profile: None)."""
import argparse
import collections
import concurrent.futures
import hashlib
import io
import os
import pathlib
import pickle
import sys
import tempfile
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import regress  # noqa: E402  (sets UNGRAVE_DATA)

FOLDER = regress.TESTS / "readings"


class Pickler(pickle.Pickler):
    def reducer_override(self, obj):
        if isinstance(obj, types.FunctionType) and '<' in obj.__qualname__:
            return type(None), ()  # (a function made in another one, as a PDF's `decode`: pickle can't)
        return NotImplemented


def code_version():
    """A hash of ungrave's code and data."""
    h = hashlib.sha256()
    src = regress.ROOT / "src" / "ungrave"
    for p in sorted(src.rglob('*')):
        if p.suffix in ('.py', '.toml', '.json') and 'gui' not in p.parts and p.name != '_version.py':
            h.update(str(p.relative_to(src)).encode() + p.read_bytes())
    return h.hexdigest()


def stamp(pdf, version):
    return f"{version} {hashlib.sha256(pdf.read_bytes()).hexdigest()}".encode()


def make(name, pdf, version):
    """Reads a score and saves its `Reading`, taken from the conversion before the score is written (which changes it); None
    for a PDF that isn't read."""
    import ungrave
    from ungrave import vector
    sys.setrecursionlimit(50000)  # (notes refer to their chord, chords to their notes...)
    got, read_score = [pickle.dumps(None)], vector.read_score

    def read(*args):
        r = read_score(*args)
        buf = io.BytesIO()
        Pickler(buf, protocol=5).dump(r)
        got[0] = buf.getvalue()
        return r
    vector.read_score = read
    try:
        with tempfile.TemporaryDirectory() as d:
            ungrave.convert(str(pdf), f"{d}/out.musicxml")
    except ungrave.UnsupportedPDF:
        pass
    finally:
        vector.read_score = read_score
    FOLDER.mkdir(exist_ok=True)
    tmp = FOLDER / f"{name}.{os.getpid()}.tmp"
    tmp.write_bytes(stamp(pdf, version) + b'\n' + got[0])
    tmp.replace(FOLDER / f"{name}.pickle")


def load(name='', jobs=None):
    """Yields (name, `Reading`) of each test score read whose name contains `name`, those out of date read again first."""
    todo = {n: p for n, p in regress.pdfs().items() if name.lower() in n.lower()}
    version, old = code_version(), []
    for n, pdf in todo.items():
        try:
            with open(FOLDER / f"{n}.pickle", 'rb') as f:
                fresh = f.readline().rstrip(b'\n') == stamp(pdf, version)
        except OSError:
            fresh = False
        if not fresh:
            old.append(n)
    if old:
        with concurrent.futures.ProcessPoolExecutor(jobs or min(8, os.cpu_count() or 1)) as pool:
            for j in [pool.submit(make, n, todo[n], version) for n in old]:
                j.result()
    for n in todo:
        with open(FOLDER / f"{n}.pickle", 'rb') as f:
            f.readline()
            r = pickle.load(f)
        if r is not None:
            yield n, r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('name', nargs='?', default='', help="only the scores whose name contains this")
    a = ap.parse_args()
    kinds = ('stem', 'beam', 'flag', 'dot', 'accidental', 'articulation', 'tie', 'slur')
    head = ('pages', 'systems', 'staves', 'measures', 'notes', 'rests', 'warnings') + kinds
    print(f"{'':44}" + ''.join(f"{h[:9]:>10}" for h in head))
    for n, r in load(a.name):
        staves = [sd for s in r.systems for sd in s]
        links = collections.Counter(k.kind for s in r.systems for k in s.links.links)
        row = [len(r.pages), len(r.systems), len(staves), max(map(len, r.parts)), sum(len(c) for sd in staves for c in sd.chords),
               sum(len(sd.rests) for sd in staves), len(r.warnings)] + [links[k] for k in kinds]
        print(f"{n[:43]:44}" + ''.join(f"{v:>10}" for v in row))


if __name__ == '__main__':
    main()
