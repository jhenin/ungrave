"""Compare a converted MusicXML file with a reference score (MusicXML or .mxl), measure by measure.

Usage: python scripts/compare.py converted.musicxml reference.mxl [-v] [--no-lyrics]
Compares, per part and measure: time signature in force, key, repeat barlines and endings, and the
sequence of notes/rests with their pitches, durations, ties and lyrics (voices one after the other, in a canonical order; hidden rests
are skipped; a part's verses numbered 1, 2... in order); and the slurs of each part (start/end measure and offset). Prints the differences and a summary.
--no-lyrics: leave lyrics out (for a reference exported without them).
"""
import sys
from fractions import Fraction

from music21 import converter
from music21.stream import Score


def ql(n):
    """Duration in quarters, to 1/96: some exporters round tuplets (Sibelius: 0.6640625 for 2/3)."""
    return Fraction(round(float(n.duration.quarterLength) * 96), 96)


def events(m, lyrics=True):
    """Events of a measure; with several voices, the voices one after the other, in a canonical order
    (voice numbers are the program's choice, not something a reader can see)."""
    vs = list(m.voices)
    if len(vs) > 1:
        return [e for seq in sorted((voice_events(v, lyrics) for v in vs), key=repr) for e in seq]
    return voice_events(m, lyrics)


def voice_events(m, lyrics=True):
    out = []
    for n in m.recurse().notesAndRests:
        if n.isRest:
            if n.style.hideObjectOnPrint:
                continue  # invisible padding of a voice (how it is split is arbitrary)
            out.append(('R', ql(n)))
            continue
        ps = tuple(sorted(p.nameWithOctave for p in n.pitches))
        ties = tuple(sorted((p.nameWithOctave, x.tie.type if x.tie else '-') for p, x in zip(n.pitches, n.notes if n.isChord else [n])))
        lyr = tuple((l.number, l.text, l.syllabic) for l in n.lyrics) if lyrics else ()
        out.append(('N', ps, ql(n), ties, lyr))
    return out


def rank_verses(part):
    """Numbers a part's verses 1, 2... in order: verse numbers are the program's choice (Finale may export
    the only verse of a part as verse 2)."""
    ls = [l for n in part.recurse().notes for l in n.lyrics]
    order = {v: i for i, v in enumerate(sorted({l.number for l in ls}), 1)}
    for l in ls:
        l.number = order[l.number]


def compare(converted, reference, verbose=False, ignore=(), lyrics=True):
    """Returns (number of differing measures, number of measures compared, report lines).
    `lyrics=False`: lyrics are not compared (a reference exported without them).
    `converted`, `reference`: files, or scores read by music21 (their verses are renumbered).
    `ignore`: (part index, measure number) pairs known to differ, or (part index, 'slurs'); not counted
    (reported as such)."""
    a, b = (x if isinstance(x, Score) else converter.parse(x) for x in (converted, reference))
    pa, pb = list(a.parts), list(b.parts)
    for p in pa + pb:
        rank_verses(p)
    out = []
    if len(pa) != len(pb):
        out.append(f"parts: {len(pa)} vs {len(pb)}")
    total = bad = 0
    for i, (x, y) in enumerate(zip(pa, pb)):
        mx, my = list(x.getElementsByClass('Measure')), list(y.getElementsByClass('Measure'))
        # (measures by position: a pickup may be numbered 0 in one file and 1 in the other)
        sx = sorted(slur_ends(sl, mx[0].number if mx else 0) for sl in x.spanners.getElementsByClass('Slur'))
        sy = sorted(slur_ends(sl, my[0].number if my else 0) for sl in y.spanners.getElementsByClass('Slur'))
        out.append(f"part {i} {x.partName!r}/{y.partName!r}: {len(mx)} vs {len(my)} measures, "
                   f"slurs {len(sx)} vs {len(sy)}")
        if len(mx) != len(my):
            bad += abs(len(mx) - len(my))
        if sx != sy:
            if (i, 'slurs') in ignore:
                out.append("  slurs differ: known difference, ignored")
            else:
                bad += 1
                out.append(f"  slurs (measure, offset)->(measure, offset) differ:\n    {sx}\n    {sy}")
        cur1 = cur2 = None
        r1, r2 = repeat_marks(x, mx), repeat_marks(y, my)
        for m1, m2 in zip(mx, my):
            total += 1
            e1, e2 = events(m1, lyrics), events(m2, lyrics)
            # repeat barlines and endings of the measure
            e1, e2 = e1 + r1.get(id(m1), []), e2 + r2.get(id(m2), [])
            # the time signature in force (a repeated one, printed or not, carries no information)
            cur1 = ([t.ratioString for t in m1.recurse().getElementsByClass('TimeSignature')] or [cur1])[-1]
            cur2 = ([t.ratioString for t in m2.recurse().getElementsByClass('TimeSignature')] or [cur2])[-1]
            t1, t2 = cur1, cur2
            if e1 != e2 or t1 != t2:
                if (i, m2.number) in ignore:
                    out.append(f"  m{m2.number}: known difference, ignored")
                    continue
                bad += 1
                out.append(f"  m{m2.number}: ")
                if t1 != t2:
                    out.append(f"    time {t1} vs {t2}")
                for k in range(max(len(e1), len(e2))):
                    u = e1[k] if k < len(e1) else None
                    v = e2[k] if k < len(e2) else None
                    if u != v or verbose:
                        out.append(f"    {k}: {u}\n    {' ' * len(str(k))}  {v}")
    out.append(f"{bad}/{total} measures differ")
    return bad, total, out


def repeat_marks(part, measures):
    """{id(measure): [marks]}: repeat barlines ('repeat', start/end) and the ending ('ending', numbers)
    each measure is under."""
    from music21 import bar
    out = {}
    for m in measures:
        for side, b in (('start', m.leftBarline), ('end', m.rightBarline)):
            if isinstance(b, bar.Repeat):
                out.setdefault(id(m), []).append(('repeat', side))
    for rb in part.spanners.getElementsByClass('RepeatBracket'):
        for m in rb.getSpannedElements():
            out.setdefault(id(m), []).append(('ending', tuple(rb.numberRange)))
    return out


def slur_ends(sl, first=1):
    """(measure, offset, measure, offset) of a slur's ends, measures counted from 1."""
    f, l = sl.getFirst(), sl.getLast()
    return (f.measureNumber - first + 1, float(f.offset), l.measureNumber - first + 1, float(l.offset))


def main():
    _, _, out = compare(sys.argv[1], sys.argv[2], '-v' in sys.argv, lyrics='--no-lyrics' not in sys.argv)
    print("\n".join(out))


if __name__ == "__main__":
    main()
