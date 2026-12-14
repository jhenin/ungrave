"""The self-assessment of each system of a conversion (`vector.assess_system`): no reference needed.

Usage: python scripts/assess.py [in.pdf ...] [-s BACKEND] [-a]     (no PDF: the test scores, as `readings.py` saved them)
Prints, per PDF, the total over its systems and the systems that aren't clean (all of them with -a), each
with its components (rhythm, onsets, warnings by category), and what is wrong with the links between symbols
(`graph.check`: a dot of no note, a half note without its stem...), which the total leaves out. Encore has none (its own reader).
"""
import argparse
import collections
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ungrave import BACKENDS, UnsupportedPDF, detect_why  # noqa: E402


def assess(src, source=None):
    """[(place, assessment)] for `src`, or None when its backend has no self-assessment."""
    name = source or detect_why(src)[0]
    if name is None:
        return None
    with tempfile.TemporaryDirectory() as d:
        logs = BACKENDS[name].convert(src, str(pathlib.Path(d) / "out.musicxml"))
    return getattr(logs, 'assessment', None)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('pdfs', nargs='*')
    ap.add_argument('-s', '--source', choices=sorted(BACKENDS))
    ap.add_argument('-a', '--all', action='store_true', help='print every system, clean ones too')
    a = ap.parse_args()
    saved = {}
    if not a.pdfs:
        import readings
        saved = {n: [(f"p{s[0].page} s{s[0].sysno}", s.assessment) for s in r.systems] for n, r in readings.load()}
    for src in a.pdfs or saved:
        try:
            res = saved[src] if src in saved else assess(src, a.source)
        except UnsupportedPDF as e:
            print(f"{src}: not read ({e})")
            continue
        if res is None:
            print(f"{src}: no self-assessment")
            continue
        total = sum(r['total'] or 0 for _, r in res)
        print(f"{src}: total {total} over {len(res)} systems ({sum(1 for _, r in res if r['total'])} not clean)")
        for place, r in res:
            if 'error' in r:
                print(f"  {place}: not assessed ({r['error']})")
                continue
            if r['total'] or a.all:
                w = ', '.join(f"{n}x {k}" for k, n in sorted(r['warnings'].items()))
                print(f"  {place}: {r['total']}  rhythm {r['rhythm']}  onsets {r['onsets']}" + (f"  [{w}]" if w else ''))
                for s_, m_, got, want in r.get('where', []):
                    print(f"      {f'staff {s_}' if s_ else 'all staves'} measure {m_} of the system: {got} vs {want}")
            if r['links']:
                print(f"  {place}: links (not in the total)")
                for what, n in sorted(collections.Counter((w, s) for w, s, _ in r['links']).items()):
                    xs = ' '.join(f'{x:.0f}' for w, s, x in r['links'] if (w, s) == what)
                    print(f"      staff {what[1]}: {n}x {what[0]}, at x {xs}")


if __name__ == '__main__':
    main()
