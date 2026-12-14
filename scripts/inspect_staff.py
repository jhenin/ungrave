"""Debugging aid: dump what the converter sees on one staff of one system.

Usage: python scripts/inspect_staff.py input.pdf PAGE SYSTEM STAFF [X0 X1]
       (PAGE, SYSTEM and STAFF count from 1, as in the warnings; X0/X1 restrict to a horizontal range in pt)
The backend is detected from the PDF (musescore, finale, sibelius, encore...).
Prints chords (position, glyph, stem, beams, duration, beam types) with what each note is linked to and how far it is
(`graph.LinkGraph`), rests, the remaining glyphs (anything unrecognised shows up here), and the beam shapes near the staff.
"""
import sys


from ungrave import detect, profile_for, vector
from ungrave.model import replace


def main():
    pdf, pg, sysi, staffi = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    x0, x1 = (float(sys.argv[5]), float(sys.argv[6])) if len(sys.argv) > 6 else (0, 1e9)
    backend = detect(pdf)
    fnt = profile_for(pdf, backend)
    if fnt is None:
        sys.exit(f"{pdf}: no backend recognises this PDF")
    doc, _, scale = vector.lay_out_score(pdf, fnt)
    if scale != 1:
        print(f"(the pages are read {scale:.2f} times as large: so are the positions)")
    page = doc[pg - 1]
    beams = vector.read_page(page, fnt).beams
    systems, _ = vector.parse_page(page, pg, print, fnt=fnt)
    skip = set(fnt.NOTEHEADS)

    def show(c):
        if len(c) != 1:
            return repr(c)  # '' (a glyph decoded to nothing) or a '<name>'
        return f"U+{ord(c):04X}" if ord(c) > 0x2FFF else c
    links = systems[sysi - 1].links
    sd = systems[sysi - 1][staffi - 1]

    def drawn(link):
        """A link's other end and its distance: "accidental ♯ 1.2 sp (before)"."""
        a = link.a
        what = show(a.c) if hasattr(a, 'c') else ''
        return ' '.join(p for p in (link.kind, what, '' if link.distance is None else f'{link.distance:.2f} sp',
                                    link.rule and f'({link.rule})') if p)
    st = sd.staff
    print('backend', backend, ' staff bottom line y =', round(st.yb, 1), ' barlines x =', [round(b, 1) for b in sd.bars],
          ' key =', st.key, ' clef =', st.clef, ' label =', sd.label)
    for ch in sd.chords:
        h = ch[0]
        if x0 <= h.x <= x1:
            print('N', round(h.x, 1), [round(n.y, 1) for n in ch], show(h.g.c), 'voice', h.voice,
                  'stem', h.stem and tuple(round(v, 1) for v in h.stem),
                  'beams', h.beams, 'dots', h.dots, 'dur', h.dur, h.beam_types,
                  'ties', [(n.tie_start, n.tie_stop) for n in ch],
                  'slurs', [(n.slur_start, n.slur_stop) for n in ch], 'lyrics', h.lyrics, 'artic', h.artic)
            for n in ch:
                got = [drawn(k) for k in links.of(n) if k.kind != 'chord']
                if n is h:
                    got += [drawn(k) for s in links.ends(n, 'stem') for k in links.of(s) if k.kind in ('beam', 'flag')]
                print('    links of', round(n.y, 1), ':', '; '.join(got))
    for r in sd.rests:
        if x0 <= r.x <= x1:
            print('R', replace(r, glyph=show(r.glyph)))
    for g in sorted(sd.glyphs, key=lambda g: g.x):
        if x0 <= g.x <= x1 and g.c not in skip:
            print('G', show(g.c), round(g.x, 1), round(g.y, 1), '' if links.of(g) else 'not linked')
    for b in beams:
        if b.x1 >= x0 and b.x0 <= x1 and st.yb - 45 < b.y0 < st.yb + 30:
            print('B', round(b.x0, 1), round(b.y0, 1), round(b.x1, 1), round(b.y1, 1))


if __name__ == "__main__":
    main()
