"""Debugging aid: dump what the converter sees on one staff of one system.

Usage: python scripts/inspect_staff.py input.pdf PAGE SYSTEM STAFF [X0 X1]
       (PAGE, SYSTEM and STAFF count from 1, as in the warnings; X0/X1 restrict to a horizontal range in pt)
The backend is detected from the PDF (encore, or one of the vector backends: musescore, finale,
sibelius...).
Prints chords (position, glyph, stem, beams, duration, beam types), rests, the remaining glyphs
(anything unrecognised shows up here), and the beam shapes near the staff.
"""
import sys

import pymupdf

from ungrave import detect, profile_for, vector
from ungrave import encore as E


def main():
    pdf, pg, sysi, staffi = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    x0, x1 = (float(sys.argv[5]), float(sys.argv[6])) if len(sys.argv) > 6 else (0, 1e9)
    page = pymupdf.open(pdf)[pg - 1]
    backend = detect(pdf)
    if backend != 'encore':
        fnt = profile_for(pdf, backend)
        beams = vector.read_page(page, fnt)['beams']
        systems, _, _ = vector.parse_page(page, pg, print, fnt=fnt)
        skip = set(fnt.NOTEHEADS)

        def show(c):
            if len(c) != 1:
                return repr(c)  # '' (a glyph decoded to nothing) or a '<name>'
            return f"U+{ord(c):04X}" if ord(c) > 0x2FFF else c
    else:
        _, _, beams, _ = E.read_page(page)
        systems, _ = E.parse_page(page, pg, print)
        skip = set('=l»«œˆ˙')

        def show(c):
            return c
    sd = systems[sysi - 1][staffi - 1]
    st = sd['staff']
    print('backend', backend, ' staff bottom line y =', round(st.yb, 1), ' barlines x =', [round(b, 1) for b in sd['bars']],
          ' key =', st.key, ' clef =', st.clef, ' label =', sd.get('label'))
    for ch in sd['chords']:
        h = ch[0]
        if x0 <= h.x <= x1:
            print('N', round(h.x, 1), [round(n.y, 1) for n in ch], show(h.g.c), 'voice', getattr(h, 'voice', 1),
                  'stem', h.stem and tuple(round(v, 1) for v in h.stem),
                  'beams', h.beams, 'dots', h.dots, 'dur', h.dur, h.beam_types,
                  'ties', [(n.tie_start, n.tie_stop) for n in ch],
                  'slurs', [(n.slur_start, n.slur_stop) for n in ch], 'lyrics', h.lyrics, 'artic', h.artic)
    for r in sd['rests']:
        if x0 <= r['x'] <= x1:
            print('R', dict(r, glyph=show(r['glyph'])))
    for g in sorted(sd['glyphs'], key=lambda g: g.x):
        if x0 <= g.x <= x1 and g.c not in skip:
            print('G', show(g.c), round(g.x, 1), round(g.y, 1))
    for b in beams:
        if b.x1 >= x0 and b.x0 <= x1 and st.yb - 45 < b.y0 < st.yb + 30:
            print('B', round(b.x0, 1), round(b.y0, 1), round(b.x1, 1), round(b.y1, 1))


if __name__ == "__main__":
    main()
