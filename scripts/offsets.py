"""How far apart linked elements are: offsets of each link `vector.parse_page` made, against the nearest rival.

Usage: python scripts/offsets.py [PDF ...] [--csv rows.csv] [--kind KIND ...]
       (default: every PDF in tests/ and tests/private/ read by a vector backend; Encore has its own reader)

For each link kind, the offset (in staff spaces of the staff) of the links the reader *accepted*, and of the
nearest *rival* (the same measure taken to the next-best candidate, which the reader did not choose). Printed per
backend as histograms in bins of 0.1 sp (each column scaled to its own peak), with the reader's current rule,
the accepted range (1st-99th percentile) and how many rivals fall inside it. A threshold belongs in the gap after
the accepted range; rivals inside it can't be told apart by that distance alone (the reader then relies on other
cues: side, direction, height...).

Read-only: it parses pages as the conversion does, and measures what came out. Kinds:
  stem_edge    head <-> its stem: distance of the stem's x from the nearer side of the head (rival: the nearest
               other vertical line covering the head's height)
  stem_beyond  how far the stem runs past the chord's outermost head (no rival)
  flag_dist    flag origin <-> nearest stem tip (rival: the second-nearest tip)
  flag_dx      flag origin <-> that stem's x (accepted only; signed)
  flag_dy      flag origin <-> that stem's tip, vertically (accepted only; signed)
  beam_tip     first beam (at the stem's x) <-> stem tip (rival: beams crossing the stem x within 4 sp of its tip
               that were not kept)
  beam_gap     between successive beam levels on one stem
  dot_gap      dot (not after a rest) <-> right edge of the nearest head on its left at its height, within 4 sp
               (accepted: that head's chord has dots; else a rival too, e.g. a staccato; rival: the nearest head
               of another chord)
  dot_dy       that dot's height relative to the head (accepted only)
  acc_gap      accidental's right edge <-> its head (rival: the next head to the right at the same height)
  acc_dy       accidental <-> its head, vertically
  artic_dx     articulation centre <-> centre of the chord it was attached to (rival: the nearest chord at
               another x; chords at one x are voices, not told apart by x)
"""
import argparse
import collections
import csv
import math
import pathlib
import sys

import pymupdf

from ungrave import detect, profile_for, vector

ROOT = pathlib.Path(__file__).resolve().parent.parent

# the reader's current rules, as written in vector.py (`parse_staff`), for reference beside the histograms
RULES = {
    'stem_edge': "up stem: x in [head x + 0.6 w, head right + 0.6 pt]; down stem: |x - head x| < 0.6 pt; "
                 "head within the stem's y range +/- 0.6 sp",
    'stem_beyond': "a stem reaches ~3 sp past its last head (penalty if < 2 sp)",
    'flag_dist': "flag origin at the tip, or along the stem (see flag_dx, flag_dy)",
    'flag_dx': "|flag x - stem x| < 1 pt",
    'flag_dy': "|flag y - tip| < 1.5 sp, or along the stem above the head's space (-0.75 sp)",
    'beam_tip': "beam mid-height at the stem within the stem +/- 0.5 sp and < 3.5 sp from the tip; "
                "levels stack from the tip, < 1.5 sp apart",
    'beam_gap': "successive levels < 1.5 sp apart",
    'dot_gap': "0 < dot x - head right < 2.5 sp (staccato excluded first: centred over/under a head)",
    'dot_dy': "-0.8 sp <= dot y - head y <= 0.6 sp",
    'acc_gap': "head within 5 sp right of the accidental's origin, nearest",
    'acc_dy': "|accidental y - head y| < 0.3 sp",
    'artic_dx': "|glyph centre - chord centre| < 1.2 sp",
}
RANGE = {  # histogram range (sp) per kind
    'stem_edge': (-0.5, 3), 'stem_beyond': (0, 6), 'flag_dist': (0, 6), 'flag_dx': (-1, 3), 'flag_dy': (-3, 3), 'beam_tip': (0, 4),
    'beam_gap': (0, 3), 'dot_gap': (-0.5, 4), 'dot_dy': (-1.5, 1.5), 'acc_gap': (-0.5, 6), 'acc_dy': (-1, 1),
    'artic_dx': (0, 4),
}


def pdfs_default():
    out = []
    for d in (ROOT / 'tests', ROOT / 'tests' / 'private'):
        out += sorted(p for p in d.glob('*.pdf') if not p.name.endswith('.proof.pdf'))
    return out


def geom(r):
    return (round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1))


def measure_page(page, pno, fnt):
    """Rows (kind, accepted: bool, value in sp) of one page."""
    P = vector.read_page(page, fnt)
    systems, _, _ = vector.parse_page(page, pno, lambda m: None, fnt=fnt)
    vl, beams = P['vl'], P['beams']
    rows = []

    def add(kind, ok, v):
        if v is not None and math.isfinite(v):
            rows.append((kind, ok, v))
    for sysd in systems:
        for sd in sysd:
            st = sd['staff']
            sp = getattr(st, 'sp', None) or 4.0
            bars = sd['bars']
            chords = sd['chords']
            heads = [h for ch in chords for h in ch]
            gs = sd.get('glyphs', [])
            # verticals that could be stems (not this staff's barlines)
            vert = [v for v in vl if not any(abs(v[0] - b) < 0.5 for b in bars)
                    and v[1] < st.yb + 4 * sp and v[2] > st.top - 4 * sp]

            def edge(h, x):
                return min(abs(x - h.x), abs(x - (h.x + h.w)))
            # stems
            for ch in chords:
                h0 = ch[0]
                if not h0.stem:
                    continue
                sx, tip, d = h0.stem
                for h in ch:
                    add('stem_edge', True, edge(h, sx) / sp)
                    riv = [edge(h, v[0]) for v in vert if abs(v[0] - sx) > 0.3
                           and v[1] - 0.6 * sp <= h.y <= v[2] + 0.6 * sp]
                    if riv:
                        add('stem_edge', False, min(riv) / sp)
                outer = min(h.y for h in ch) if d < 0 else max(h.y for h in ch)
                add('stem_beyond', True, abs(outer - tip) / sp)
            # flags: distance to the nearest stem tip (rival: the second-nearest), and the offset from it
            tips = [(ch[0].stem[0], ch[0].stem[1]) for ch in chords if ch[0].stem]
            for g in gs:
                if g.c in fnt.FLAGS and tips:
                    near = sorted(tips, key=lambda t: math.hypot(g.x - t[0], g.y - t[1]))
                    add('flag_dist', True, math.hypot(g.x - near[0][0], g.y - near[0][1]) / sp)
                    add('flag_dx', True, (g.x - near[0][0]) / sp)
                    add('flag_dy', True, (g.y - near[0][1]) / sp)
                    if len(near) > 1:
                        add('flag_dist', False, math.hypot(g.x - near[1][0], g.y - near[1][1]) / sp)
            # beams: rivals are the beams crossing the stem's x near its tip (within 4 sp) that it didn't take
            for ch in chords:
                h0 = ch[0]
                if not h0.stem or not h0.beam_rects:
                    continue
                sx, tip, d = h0.stem
                ys = sorted((r.ymid_at(min(max(sx, r.x0), r.x1)) for r in h0.beam_rects), key=lambda y: abs(y - tip))
                add('beam_tip', True, abs(ys[0] - tip) / sp)
                for a, b in zip(ys, ys[1:]):
                    add('beam_gap', True, abs(b - a) / sp)
                # (by geometry: `beams` come from a second reading of the page, other objects than the reader's)
                kept = {geom(r) for r in h0.beam_rects}
                for r in beams:
                    if geom(r) not in kept and r.x0 - 0.5 <= sx <= r.x1 + 0.5:
                        dy = abs(r.ymid_at(min(max(sx, r.x0), r.x1)) - tip)
                        if dy < 4 * sp:
                            add('beam_tip', False, dy / sp)
            # augmentation dots (not those following a rest): gap to the nearest head on the left at the dot's
            # height (rival: the nearest head of another chord)
            rests = sd.get('rests', [])
            for g in gs:
                if g.c != fnt.DOT or any(0 < g.x - r['x'] < 3 * sp and abs(g.y - r['y']) < 1.5 * sp for r in rests):
                    continue
                left = sorted((h for h in heads if h.x + 0.5 * h.w < g.x < h.x + h.w + 4 * sp
                               and abs(g.y - h.y) < 1.0 * sp), key=lambda h: g.x - (h.x + h.w))
                if not left:
                    continue
                h = left[0]
                ok = any(n.dots for n in h.chord)
                add('dot_gap', ok, (g.x - (h.x + h.w)) / sp)
                if ok:
                    add('dot_dy', True, (g.y - h.y) / sp)
                    other = [o for o in left[1:] if o not in h.chord]
                    if other:
                        add('dot_gap', False, (g.x - (other[0].x + other[0].w)) / sp)
            # accidentals (the glyph at the head's accidental x, nearest in height: chords stack them)
            accg = [g for g in gs if g.c in fnt.ACCID]
            for h in heads:
                ax = getattr(h, 'acc_x', None)
                if h.acc is None or ax is None or h.ficta:
                    continue
                g = min((g for g in accg if abs(g.x - ax) < 0.01), key=lambda g: abs(g.y - h.y), default=None)
                if g is None:
                    continue
                add('acc_gap', True, (h.x - g.bbox[2]) / sp)
                add('acc_dy', True, (g.y - h.y) / sp)
                riv = [o.x - g.bbox[2] for o in heads if o is not h and o.x > h.x + 0.5 and abs(o.y - g.y) < 0.3 * sp]
                if riv:
                    add('acc_gap', False, min(riv) / sp)
            # articulations attached to a chord (its `artic` has the glyph's meaning): distance to that chord's
            # centre; rival: the nearest chord at another x (chords at one x are voices: not told apart by x)
            for g in gs:
                a = fnt.ARTIC.get(g.c)
                if a is None or a == 'breath' or g.c in fnt.NOTEHEADS or g.c == fnt.DOT:
                    continue
                gx = (g.bbox[0] + g.bbox[2]) / 2
                byd = sorted(chords, key=lambda ch: abs(gx - (ch[0].x + ch[0].w / 2)))
                own = next((ch for ch in byd if a in ch[0].artic), None)
                if own is None:
                    continue
                oc = own[0].x + own[0].w / 2
                add('artic_dx', True, abs(gx - oc) / sp)
                riv = [abs(gx - (ch[0].x + ch[0].w / 2)) for ch in byd if abs(ch[0].x - own[0].x) > 0.5 * sp]
                if riv:
                    add('artic_dx', False, min(riv) / sp)
    return rows


def histogram(kind, acc, riv, width=40):
    lo, hi = RANGE[kind]
    nb = int(round((hi - lo) / 0.1))
    ca, cr = [0] * nb, [0] * nb
    out_a = out_r = 0
    for v, c in ((v, ca) for v in acc):
        i = int(math.floor((v - lo) / 0.1))
        if 0 <= i < nb:
            c[i] += 1
        else:
            out_a += 1
    for v in riv:
        i = int(math.floor((v - lo) / 0.1))
        if 0 <= i < nb:
            cr[i] += 1
        else:
            out_r += 1
    ta, tr = max(ca + [1]), max(cr + [1])  # (each column on its own scale)
    lines = []
    for i in range(nb):
        if ca[i] or cr[i]:
            a = '#' * max(1 if ca[i] else 0, round(width * ca[i] / ta))
            r = '.' * max(1 if cr[i] else 0, round(width * cr[i] / tr))
            lines.append(f"   {lo + i * 0.1:5.1f} {a:<{width}} {ca[i]:>6}  {r:<{width}} {cr[i]:>6}")
    if out_a or out_r:
        lines.append(f"   outside {lo}..{hi}: {out_a} accepted, {out_r} rivals")
    return lines


def pct(vals, q):
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int(q * (len(s) - 1))))] if s else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('pdfs', nargs='*')
    ap.add_argument('--csv', help='write every row (pdf, backend, page, kind, accepted, value) to this file')
    ap.add_argument('--kind', action='append', help='only these kinds')
    a = ap.parse_args()
    pdfs = [pathlib.Path(p) for p in a.pdfs] or pdfs_default()
    data = collections.defaultdict(lambda: ([], []))  # (backend, kind) -> (accepted, rivals)
    allrows = []
    for pdf in pdfs:
        try:
            backend = detect(str(pdf))
            fnt = profile_for(str(pdf), backend)
        except Exception as e:
            print(f"{pdf.name}: skipped ({e})", file=sys.stderr)
            continue
        if fnt is None:
            print(f"{pdf.name}: skipped (backend {backend}: no vector profile)", file=sys.stderr)
            continue
        doc = pymupdf.open(pdf)
        n = 0
        for pno, page in enumerate(doc, 1):
            try:
                rows = measure_page(page, pno, fnt)
            except Exception as e:
                print(f"{pdf.name} p{pno}: {e}", file=sys.stderr)
                continue
            for kind, ok, v in rows:
                if a.kind and kind not in a.kind:
                    continue
                data[(backend, kind)][0 if ok else 1].append(v)
                allrows.append((pdf.name, backend, pno, kind, int(ok), round(v, 4)))
                n += 1
        print(f"{pdf.name}: {backend}, {n} rows", file=sys.stderr)
    if a.csv:
        with open(a.csv, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['pdf', 'backend', 'page', 'kind', 'accepted', 'sp'])
            w.writerows(allrows)
    for kind in RANGE:
        keys = sorted(k for k in data if k[1] == kind)
        if not keys:
            continue
        print(f"\n=== {kind}: {RULES[kind]}")
        for key in keys:
            acc, riv = data[key]
            a01, a99 = pct(acc, 0.01), pct(acc, 0.99)
            inside = sum(1 for v in riv if a99 is not None and v <= a99)
            r01 = pct(riv, 0.01)
            msg = f"accepted {a01:.2f}..{a99:.2f} (1-99%)" if acc else 'no accepted'
            if riv:
                msg += f"; rivals from {r01:.2f} (1%), {inside} ({100 * inside / len(riv):.1f}%) within the accepted range"
            print(f"-- {key[0]}: {len(acc)} accepted, {len(riv)} rivals; {msg}")
            print(f"   {'sp':>5} {'accepted':<40} {'':>6}  {'rivals':<40}")
            print('\n'.join(histogram(kind, acc, riv)))


if __name__ == '__main__':
    main()
