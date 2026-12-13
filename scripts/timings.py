#!/usr/bin/env python3
"""Seconds spent in each stage of a conversion (reading, music21 score, accidentals..., export, proof):

    .venv/bin/python scripts/timings.py score.pdf [more.pdf] [--proof] [--profile]

--profile: the functions taking the most time, over all files (the profiler itself slows everything down)."""
import argparse
import cProfile
import os
import pathlib
import pstats
import resource
import sys
import tempfile
import time

os.environ.setdefault('UNGRAVE_DATA', '')  # (the user's glyph data: neither read nor learned)

import ungrave  # noqa: E402
from ungrave import common, vector  # noqa: E402


def timed(module, name, spent):
    """Replace `module.name` by itself, timed."""
    f = getattr(module, name)

    def g(*a, **k):
        t = time.perf_counter()
        try:
            return f(*a, **k)
        finally:
            spent[name] = spent.get(name, 0) + time.perf_counter() - t
    setattr(module, name, g)
    return f


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pdf', nargs='+')
    ap.add_argument('--proof', action='store_true', help='make the proof too')
    ap.add_argument('--profile', action='store_true')
    args = ap.parse_args()
    t = time.perf_counter()
    import music21  # noqa: F401  (its import is not the conversion's)
    print(f"import music21 {time.perf_counter() - t:.1f} s")
    spent = {}
    for module, name in ((vector, 'parse_page'), (vector, 'to_music21'), (vector, 'write_musicxml')):
        timed(module, name, spent)
    prof = cProfile.Profile() if args.profile else None
    print(f"{'':32}{'total':>8}{'read':>8}{'score':>8}{'write':>8}{'other':>8}{'proof':>8}{'MB xml':>8}{'MB mem':>8}")
    for path in args.pdf:
        spent.clear()
        with tempfile.TemporaryDirectory() as tmp:
            dst = pathlib.Path(tmp) / 'x.musicxml'
            t = time.perf_counter()
            if prof:
                prof.enable()
            warnings = ungrave.convert(path, dst)
            total = time.perf_counter() - t
            proof = None
            if args.proof:
                from ungrave.proof import make_proof
                t = time.perf_counter()
                make_proof(path, dst, warnings, pathlib.Path(tmp) / 'x.pdf', None, None)
                proof = time.perf_counter() - t
            if prof:
                prof.disable()
            size = len(common.read_musicxml(dst)) / 1e6
        r, s, w = (spent.get(k, 0) for k in ('parse_page', 'to_music21', 'write_musicxml'))
        print(f"{pathlib.Path(path).stem[:30]:32}{total:8.1f}{r:8.1f}{s:8.1f}{w:8.1f}{total - r - s - w:8.1f}"
              f"{'' if proof is None else f'{proof:.1f}':>8}{size:8.1f}"
              f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:8.0f}")
    if prof:
        for key in ('tottime', 'cumtime'):
            pstats.Stats(prof).sort_stats(key).print_stats(30)


if __name__ == '__main__':
    sys.exit(main())
