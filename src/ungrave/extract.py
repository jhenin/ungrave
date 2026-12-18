"""A page of the PDF -> `model.PageGraphic`: the symbols of the music font, texts, lines, beams and curves it draws, and
where. What a program draws in its own way (staff lines drawn as glyphs, beams as bundles of hairlines, curves in
pieces) is brought to one form here. No musical meaning beyond the glyph tables."""
import collections
import re
import unicodedata

import pymupdf

from . import common
from .model import Beam, Glyph, HLine, PageGraphic, Text, VLine, replace

# the dynamics a text span may spell (ITALIC_DYNAMICS)
DYNAMIC_WORD = re.compile(r'^(?:p{1,4}|f{1,4}|mp|mf|sf|sfz|sffz|sfp|fp|fz|rf|rfz)$')
# A fill whose RGB components are all under this is black: printers and publishers write black as 0.004 grey (PrimoPDF) or
# (0.011, 0.015, 0.022); marks written on a page by hand were 0.29.
NEAR_BLACK = 0.1
# A line thinner than this (points) is one of a bundle drawing a thicker one, a device pixel apart (PostScript drivers: 0.06 to 0.12
# pt): it is the printer's, whatever the size of the staves, whose own lines are 0.25 pt and more.
HAIRLINE = 0.2


class Arc:
    """A tie or slur: filled lens shape; (xa, ya) and (xb, yb) are its two tips."""

    def __init__(self, d):
        # the tips: leftmost and rightmost on-curve points (the shape may start with a short end cap,
        # Capella; control points are left out, they can reach beyond the tips)
        pts = [p for it in d["items"] for p in (it[1], it[-1]) if hasattr(p, 'x')]
        a, b = min(pts, key=lambda p: p.x), max(pts, key=lambda p: p.x)
        self.xa, self.ya, self.xb, self.yb = a.x, a.y, b.x, b.y
        self.rect = d["rect"]

    @classmethod
    def of_pieces(cls, pieces):
        """An arc stroked in pieces (`stroked_arcs`): its tips are the outermost ends of its pieces."""
        self = cls.__new__(cls)
        pts = [p for d in pieces for it in d["items"] for p in (it[1], it[-1]) if hasattr(p, 'x')]
        a, b = min(pts, key=lambda p: p.x), max(pts, key=lambda p: p.x)
        self.xa, self.ya, self.xb, self.yb = a.x, a.y, b.x, b.y
        self.rect = pymupdf.Rect(pieces[0]["rect"])
        self.pieces = [pymupdf.Rect(d["rect"]) for d in pieces]
        for d in pieces[1:]:
            self.rect |= d["rect"]
        return self


def stroked_arcs(draws):
    """Ties and slurs drawn as stroked curves in pieces (Encore: each arc in two halves meeting end to end, each
    stroked twice, the copy a little higher): pieces with the same extent (copies) or sharing an end point are one
    arc. Returns [Arc]."""
    def ends(d):
        its = [it for it in d["items"] if it[0] in ('c', 'l')]
        return (its[0][1], its[-1][-1]) if its else ()
    pieces = [d for d in draws if d["type"] == 's' and any(it[0] == 'c' for it in d["items"])
              and (d.get("dashes") or "[] 0").strip().startswith("[]")]
    parent = list(range(len(pieces)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, a in enumerate(pieces):
        ra, ea = a["rect"], ends(a)
        for j in range(i + 1, len(pieces)):
            b = pieces[j]
            rb, eb = b["rect"], ends(b)
            copy = abs(ra.x0 - rb.x0) < 0.5 and abs(ra.x1 - rb.x1) < 0.5 and ra.y0 < rb.y1 + 0.5 and rb.y0 < ra.y1 + 0.5
            joint = any(abs(p.x - q.x) < 0.5 and abs(p.y - q.y) < 1.0 for p in ea for q in eb)
            if copy or joint:
                parent[root(i)] = root(j)
    groups = collections.defaultdict(list)
    for i, d in enumerate(pieces):
        groups[root(i)].append(d)
    return [Arc.of_pieces(g) for g in groups.values()]


def dashed_arcs(arcs):
    """A dashed slur drawn as a filled shape per dash (an editor's slur, Sibelius): four or more short arcs of about one
    length, each starting where the one before ends but for a gap shorter than a dash, at about its height, are one arc,
    from the first one's left tip to the last one's right tip. Returns the arcs, the dashes replaced by their slurs."""
    if len(arcs) < 4:
        return arcs
    short = sorted((a for a in arcs if 0.5 < a.xb - a.xa < 4), key=lambda a: a.xa)
    used, out = set(), []
    for i, a in enumerate(short):
        if id(a) in used:
            continue
        chain = [a]
        for b in short[i + 1:]:
            e = chain[-1]
            size = e.xb - e.xa
            if b.xa - e.xb > size:
                break
            # (a dash's tips may be either corner of its ends: a dash's length of tolerance in height, twice near the
            # ends of a short steep slur)
            if id(b) not in used and b.xa > e.xb and abs(b.ya - e.yb) < size and (b.xb - b.xa) > 0.4 * size:
                chain.append(b)
        if len(chain) >= 4:
            used.update(id(b) for b in chain)
            whole = Arc.__new__(Arc)
            whole.xa, whole.ya, whole.xb, whole.yb = a.xa, a.ya, chain[-1].xb, chain[-1].yb
            whole.rect = pymupdf.Rect(a.rect)
            for b in chain[1:]:
                whole.rect |= b.rect
            whole.dashed = True
            out.append(whole)
    return [a for a in arcs if id(a) not in used] + out


def read_spans(page, fnt):
    """The characters of a page: its glyphs, decoded ([Glyph], those of text fonts too), its text spans ([Text]), and the
    lyric hyphens drawn in the music font of a page read by its glyphs' shapes, as lines."""
    from .fonts import textfonts  # (here: the font modules import this one)
    raw = page.get_text("rawdict")
    placed = fnt.PLACED.get(page.number)
    if placed:
        from .fonts import outlines
    glyphs, spans, hyphens = [], [], []
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if not s["chars"]:
                    continue
                letters = textfonts.letters(s["font"])
                txt = "".join(letters.get(c["c"], c["c"]) for c in s["chars"])
                spans.append(Text(font=s["font"], size=round(s["size"], 1), text=txt,
                                  x0=s["bbox"][0], x1=s["bbox"][2], y=s["chars"][0]["origin"][1],
                                  top=s["bbox"][1], flags=s["flags"],
                                  chars=[(letters.get(c["c"], c["c"]), c["origin"][0], c["bbox"][2]) for c in s["chars"]]))
                if abs(l["dir"][0]) < 0.1 and txt.strip():
                    # (written upwards beside a bracket, "Coro I": its height is its middle's)
                    spans[-1].upwards = True
                    spans[-1].y = (s["bbox"][1] + s["bbox"][3]) / 2 + 0.3 * spans[-1].size
                for c in s["chars"]:
                    ch = None
                    if placed:
                        ch = outlines.find(placed, s["font"].split('+')[-1], *c["origin"])
                        if ch == '\u2010':
                            # the hyphen between two syllables, drawn in the music font: a line, as elsewhere
                            x, size = c["origin"][0], s["size"]
                            hyphens.append((x, x + 0.24 * size, c["origin"][1] - 0.21 * size, 0.05 * size))
                            continue
                    if ch is None:
                        ch = fnt.decode(c["c"], s["font"]) if fnt.decode else c["c"]
                    x, bb = c["origin"][0], c["bbox"]
                    if fnt.DOT_IN_BOX and ch == fnt.DOT:
                        # the dot is drawn at the right end of a wide box whose origin is at the note
                        x = bb[2] - fnt.DOT_IN_BOX[0] * s["size"]
                        bb = (x, bb[1], bb[2] - fnt.DOT_IN_BOX[1] * s["size"], bb[3])
                    size = s["size"]
                    if fnt.BRACE_HEIGHT and ch in fnt.BRACE_GLYPHS and s.get("ascender", 0) - s.get("descender", 0) > 0.5:
                        # (a brace stretched to its staves is taller than wide: the span's size is the mean of both
                        # scales, the height of the character's box over the font's line height the vertical one)
                        size = (bb[3] - bb[1]) / (s["ascender"] - s["descender"])
                    # (a brace's origin is at its bottom; its text box says nothing of its height)
                    if fnt.BRACE_HEIGHT and ch in fnt.BRACE_GLYPHS:
                        bb = (bb[0], c["origin"][1] - fnt.BRACE_HEIGHT * size, bb[2], c["origin"][1])
                    glyphs.append(Glyph(ch, x, c["origin"][1], size, s["font"], bb))
    return glyphs, spans, hyphens


# spacing accents, as text fonts hold them -> the combining ones
ACCENTS = {'´': '\u0301', '`': '\u0300', '˜': '\u0303', '~': '\u0303', 'ˆ': '\u0302', '^': '\u0302', '¨': '\u0308',
           '¯': '\u0304', '˘': '\u0306', '˙': '\u0307', '˚': '\u030a', '˝': '\u030b', 'ˇ': '\u030c', '¸': '\u0327',
           '˛': '\u0328'}
TIE = '\u0361'  # over two letters


def join_accents(spans):
    """The spans with the letters composed of several characters put together (a transliteration, "l\u0303i\u0361u"): a spacing
    accent drawn over a letter is that letter's; a small parenthesis turned on its side over two letters is their tie. The
    program sets such a letter by itself: the spans touching it, of the same size, are one with it."""
    marks = [(s, c) for s in spans if not s.upwards for c in s.chars if c[0] in ACCENTS]
    ties = [s for s in spans if s.upwards and s.text.strip() in ('(', ')')]
    if not marks and not ties:
        return spans
    # (a text printed several times a hair apart, for a bold look, is one)
    once = []
    for s in spans:
        if not any(o.text == s.text and o.font == s.font and abs(o.x0 - s.x0) < 0.1 * s.size and abs(o.y - s.y) < 0.1 * s.size
                   for o in once):
            once.append(s)
    spans = once
    marks = [(s, c) for s in spans if not s.upwards for c in s.chars if c[0] in ACCENTS]
    ties = [s for s in spans if s.upwards and s.text.strip() in ('(', ')')]
    chars = {id(s): [list(c) for c in s.chars] for s in spans}
    gone, composed = set(), set()

    def letters_near(y, x0, x1):
        """[(span, place of a letter in it)] on a line about y, between x0 and x1."""
        return [(s, k) for s in spans if not s.upwards and abs(s.y - y) < 0.5 * s.size and s.x0 < x1 and s.x1 > x0
                for k, (c, x, xe) in enumerate(s.chars) if c.isalpha() and x < x1 and xe > x0]

    def attach(s, k, mark):
        c = chars[id(s)][k]
        # (a dotless i is drawn so for the mark above it)
        c[0] = unicodedata.normalize('NFC', c[0].replace('\u0131', 'i') + mark)
        composed.add(id(s))
    for s, (c, x, xe) in marks:
        mid = (x + xe) / 2
        over = [(t, k) for t, k in letters_near(s.y, mid - 0.1, mid + 0.1) if s.size > 0.5 * t.size]
        if over:
            t, k = min(over, key=lambda o: abs((o[0].chars[o[1]][1] + o[0].chars[o[1]][2]) / 2 - mid))
            attach(t, k, ACCENTS[c])
            gone.add((id(s), x))
    for s in ties:
        under = [(t, k) for t, k in letters_near(s.y + 0.5 * s.size, s.x0, s.x1) if t.size > 1.4 * s.size]
        under.sort(key=lambda o: o[0].chars[o[1]][1])
        if len(under) == 2:
            attach(*under[0], TIE)
            composed.add(id(under[1][0]))
            gone.add((id(s), s.chars[0][1]))
    out, order = [], {id(s): i for i, s in enumerate(spans)}
    for s in sorted(spans, key=lambda s: s.x0):
        cs = [tuple(c) for c, (_, x, _) in zip(chars[id(s)], s.chars) if (id(s), x) not in gone]
        if not cs:
            continue
        if len(cs) < len(s.chars) or id(s) in composed:
            new = replace(s, text=''.join(c[0] for c in cs), chars=cs, x0=min(c[1] for c in cs), x1=max(c[2] for c in cs))
            order[id(new)] = order[id(s)]
            composed.add(id(new))
            s = new
        near = next((o for o in out if (id(o) in composed or id(s) in composed) and o.size == s.size
                     and abs(o.y - s.y) < 0.1 * s.size and abs(s.x0 - o.x1) < 0.1 * s.size), None)
        if near:
            near.chars, near.text, near.x1 = near.chars + s.chars, near.text + s.text, s.x1
            composed.add(id(near))
        else:
            out.append(s)
    return sorted(out, key=lambda s: order[id(s)])


def text_symbols(glyphs, spans, fnt):
    """Adds to the glyphs the symbols set as text (dynamics letters in a text font: Capella, Sibelius's OpusText)."""
    tsym = re.compile(fnt.TEXT_SYMBOLS)
    for s in spans:
        fname = s.font.split('+')[-1]
        if tsym.match(s.text.strip()) and fname not in fnt.extra_fonts \
                and (not fnt.TEXT_SYMBOL_FONTS or fname in fnt.TEXT_SYMBOL_FONTS
                     or (fnt.ITALIC_DYNAMICS and s.flags & 2 and DYNAMIC_WORD.match(s.text.strip()))):
            s.symbols = True
            for c, x, xe in s.chars:
                if c.strip():
                    glyphs.append(Glyph(fnt.TEXT_SYMBOL_MAP.get(c, c), x, s.y, s.size, fnt.TEXT_SYMBOL_FONT,
                                        (x, s.y - s.size, xe, s.y)))


def music_symbols(glyphs, musfonts, fnt):
    """The glyphs of the music fonts, each once."""
    mus, seen = [], set()
    for g in glyphs:
        if g.font in musfonts:
            # a symbol drawn twice at one place (Capella: clef, key and time of the piano staves) is one
            # symbol; a notehead or rest drawn twice belongs to two voices (Finale, Capella)
            k = (g.c, round(g.x, 2), round(g.y, 2))
            if g.c not in fnt.NOTEHEADS and g.c not in fnt.RESTS and k in seen:
                continue
            seen.add(k)
            mus.append(g)
    return mus


def metronome_notes(mus, texts, fnt):
    """A metronome note (and its dot) drawn in the music font, beside the text "= 60" (Capella), becomes a text of its own,
    for the metronome marks; not where the tables give the character a role on the staff. Returns the other symbols."""
    from .fonts import tables
    staff_chars = tables.known(fnt, tables.STAFF_ROLES)
    met = [g for g in mus if (g.c in fnt.MET_NOTES or g.c == fnt.MET_DOT) and g.c not in staff_chars
           and (not fnt.MET_FONTS or g.font.split('+')[-1] in fnt.MET_FONTS)]
    if met:
        mus = [g for g in mus if g not in met]
        for g in met:
            # (a text set around it, blanks where it stands, "Slowly (    60)": split there)
            gx = (g.bbox[0] + g.bbox[2]) / 2
            inside = [s for s in texts if abs(s.y - g.y) < 2 and s.x0 < gx < s.x1]
            for s in inside:
                texts.remove(s)
                for part in (c for c in s.chars if (c[1] + c[2]) / 2 < gx), \
                        (c for c in s.chars if (c[1] + c[2]) / 2 >= gx):
                    part = list(part)
                    while part and not part[0][0].strip():
                        part.pop(0)
                    while part and not part[-1][0].strip():
                        part.pop()
                    if part:
                        texts.append(replace(s, text=''.join(c[0] for c in part), x0=part[0][1], x1=part[-1][2],
                                             chars=part))
            texts.append(Text(font=g.font, size=round(g.size, 1), text=g.c, x0=g.bbox[0], x1=g.bbox[2], y=g.y,
                              flags=0, chars=[(g.c, g.x, g.bbox[2])], music=True))
    return mus


def lyric_elisions(mus, texts, fnt):
    """The tie under two syllables on one note drawn in the music font (Finale) becomes a text, in their font: on their
    baseline, touching one on each side. Returns the other symbols."""
    found = []
    for g in mus:
        if g.c and g.c in fnt.ELISION:
            line = [t for t in texts if abs(t.y - g.y) < 0.1 * t.size and not t.music]
            before = next((t for t in line if abs(g.bbox[0] - t.x1) < 0.1 * t.size), None)
            if before and any(abs(t.x0 - g.bbox[2]) < 0.1 * t.size for t in line):
                found.append(g)
                texts.append(replace(before, text='\u203f', x0=g.bbox[0], x1=g.bbox[2], chars=[('\u203f', g.x, g.bbox[2])]))
    return [g for g in mus if g not in found]


def filled_beams(d):
    """The beams drawn by one filled path."""
    # one path may hold several beams (Finale: two rectangles): one polygon per subpath
    beams, subs = [], []
    for it in d["items"]:
        if it[0] == 'l':
            a, b = (it[1].x, it[1].y), (it[2].x, it[2].y)
            if subs and subs[-1][0] == 'l' and abs(subs[-1][1][-1][0] - a[0]) < 1e-3 \
                    and abs(subs[-1][1][-1][1] - a[1]) < 1e-3:
                subs[-1][1].extend([a, b])
            else:
                subs.append(('l', [a, b]))
        elif it[0] == 're':
            q = it[1]
            subs.append(('re', [(q.x0, q.y0), (q.x1, q.y0), (q.x1, q.y1), (q.x0, q.y1)]))
        else:
            q = it[1]
            subs.append(('qu', [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]))
    polys = [pts for _, pts in subs]
    for pts in polys:
        # dedupe consecutive points of the closed polyline
        pp = []
        for p in pts:
            if not pp or abs(pp[-1][0] - p[0]) > 1e-3 or abs(pp[-1][1] - p[1]) > 1e-3:
                pp.append(p)
        r = d["rect"] if len(polys) == 1 else pymupdf.Rect(
            min(p[0] for p in pp), min(p[1] for p in pp), max(p[0] for p in pp), max(p[1] for p in pp))
        beams.append(Beam(r, pp))
    return beams


def read_shapes(page, P):
    """Adds to `P` the lines and shapes a page draws. Returns what is still to be put together: pieces of beams drawn as
    bundles of slanted hairlines (`hairline_beams`), and the horizontal lines and short vertical ones drawn alone, which
    may be a tuplet bracket's halves and their hooks."""
    slant, flat, ticks = [], [], []
    for d in common.page_drawings(page):
        kinds = {it[0] for it in d["items"]}
        if d["type"] == 's':
            if [it[0] for it in d["items"]] == ['l', 'l']:
                # tuplet bracket half: a line with a vertical hook at its outer end
                P.hooks.append(d["rect"])
            elif [it[0] for it in d["items"]] == ['l']:
                a, b = d["items"][0][1], d["items"][0][2]
                if 3 < abs(b.x - a.x) < 80 and 0.01 < abs(b.y - a.y) < 0.3 * abs(b.x - a.x):
                    # a slanted bracket half drawn alone, its hook apart (Sibelius); only used next to a
                    # tuplet number (horizontal ones are ledger lines, hyphens...)
                    P.hooks.append(d["rect"])
                elif 3 < abs(b.x - a.x) < 80 and abs(b.y - a.y) <= 0.01:
                    flat.append((a, b, d["rect"]))  # a bracket half if a hook touches one end (below)
                elif abs(b.x - a.x) <= 0.01 and 1 < abs(b.y - a.y) < 10:
                    ticks.append((a, b))
                elif 1 < abs(b.x - a.x) < 12 and 0.3 * abs(b.x - a.x) < abs(b.y - a.y) < 12:
                    P.strokes.append((a.x, a.y, b.x, b.y))  # short and steep: a figure's slash (6 slashed), a grace
                    # note's (acciaccatura)
            if [it[0] for it in d["items"]] == ['l', 'l', 'l']:
                # square bracket (Finale sub-group): vertical line with a hook at each end
                P.squares.append(d["rect"])
            is_dashed = not (d.get("dashes") or "[] 0").strip().startswith("[]")
            for it in d["items"]:
                if it[0] == 'l':
                    a, b = it[1], it[2]
                    if a.x != b.x and a.y != b.y:
                        P.slants.append((a.x, a.y, b.x, b.y))
                    if is_dashed:
                        if abs(a.y - b.y) < 0.01:
                            P.dashed.append((min(a.x, b.x), max(a.x, b.x), a.y))
                        elif abs(a.x - b.x) < 0.01:
                            P.vdashed.append(VLine(a.x, min(a.y, b.y), max(a.y, b.y), d["width"] or 0))
                    elif abs(a.y - b.y) < 0.01 and abs(a.x - b.x) > 0.01:
                        P.hlines.append((min(a.x, b.x), max(a.x, b.x), a.y, d["width"] or 0))
                    elif abs(a.x - b.x) < 0.01 and abs(a.y - b.y) > 0.01:
                        P.vlines.append((a.x, min(a.y, b.y), max(a.y, b.y), d["width"] or 0))
                    elif (d["width"] or 0) < HAIRLINE:
                        a, b = sorted((a, b), key=lambda q: q.x)
                        slant.append((a.x, a.y, b.x, b.y, d["width"] or 0))
                elif it[0] in ('re', 'qu'):
                    P.boxes.append(d["rect"])
        elif 'f' in d["type"] and d.get("fill") and len(d["fill"]) == 3 and max(d["fill"]) < NEAR_BLACK:
            r = d["rect"]
            if kinds == {'re'} and len(d["items"]) == 1 and (
                    (min(r.width, r.height) < 0.8 and max(r.width, r.height) > 4 * min(r.width, r.height))
                    or (r.width < 1.2 and r.height > 8 * r.width) or (r.width < 4 and r.height > 5 * r.width)):
                # a thin filled rectangle is a line (Capella stems and barlines; LilyPond 2.12's barlines,
                # 0.84 pt: a tall narrow one is never a beam; nor is the thick line of a final barline,
                # Capella 1.8 pt, LilyPond 2.9 pt)
                if r.height > r.width:
                    P.vlines.append(((r.x0 + r.x1) / 2, r.y0, r.y1, r.width))
                else:
                    P.hlines.append((r.x0, r.x1, (r.y0 + r.y1) / 2, r.height))
                continue
            if 'c' in kinds or (kinds == {'l'} and len(d["items"]) >= 10 and all(
                    abs(a[2].x - b[1].x) < 1e-3 and abs(a[2].y - b[1].y) < 1e-3
                    for a, b in zip(d["items"], d["items"][1:]))):
                # (a curve flattened into one polyline of many points, by a PostScript driver: beams are
                # polygons of 4 points)
                P.arcs.append(Arc(d))
            elif kinds <= {'l', 're', 'qu'}:
                P.beams += filled_beams(d)
    return slant, flat, ticks


def resize(doc, factor):
    """A copy of a PDF, in memory, with its pages `factor` times as large and all they draw."""
    doc = pymupdf.open('pdf', doc.tobytes())
    for page in doc:
        boxes = {k: [v * factor for v in r] for k in ('MediaBox', 'CropBox')
                 if (r := page_box(doc, page.xref, k))}
        pymupdf.TOOLS._insert_contents(page, f"{factor:.6f} 0 0 {factor:.6f} 0 0 cm\n".encode(), False)
        for annot in page.annots():  # (drawn in their own rectangle, not by the page's contents)
            if r := page_box(doc, annot.xref, 'Rect'):
                doc.xref_set_key(annot.xref, 'Rect', f"[{' '.join(f'{v * factor:.4f}' for v in r)}]")
        for k, r in boxes.items():
            doc.xref_set_key(page.xref, k, f"[{' '.join(f'{v:.4f}' for v in r)}]")
    return pymupdf.open('pdf', doc.tobytes())


def page_box(doc, xref, key):
    """The four numbers of a page's box, its own or inherited from the pages' tree, or None."""
    while xref:
        kind, value = doc.xref_get_key(xref, key)
        if kind == 'xref':
            value = doc.xref_object(int(value.split()[0]))
        if kind in ('array', 'xref'):
            return [float(v) for v in value.strip('[] \n').split()]
        kind, value = doc.xref_get_key(xref, 'Parent')
        xref = int(value.split()[0]) if kind == 'xref' else 0
    return None


def read_page(page, fnt):
    """The `PageGraphic` of one page: the symbols of the music font, text spans, lines and shapes."""
    glyphs, spans, hyphens = read_spans(page, fnt)
    if fnt.TEXT_SYMBOLS:
        text_symbols(glyphs, spans, fnt)
    musfonts = music_fonts(glyphs, fnt)
    mus = music_symbols(glyphs, musfonts, fnt)
    texts = [s for s in spans if s.font not in musfonts and s.text.strip()
             and not s.symbols
             and (not fnt.text_filter or fnt.text_filter(s))]
    # (a word printed twice at one place, to look bold, is one)
    texts = list({(s.text, s.font, round(s.x0, 1), round(s.y, 1)): s for s in reversed(texts)}.values())[::-1]
    mus = metronome_notes(mus, texts, fnt)
    mus = lyric_elisions(mus, texts, fnt)
    texts = join_accents(texts)
    # glyphs drawing straight lines (Encore: staff lines, stems, barlines): their ink, as lines
    ghl, gvl = [], []
    if fnt.LINE_GLYPHS:
        lg = [g for g in mus if g.c and g.c in fnt.LINE_GLYPHS]
        made = glyph_lines(page, lg, fnt)
        mus = [g for g in mus if id(g) not in made[0]]
        ghl, gvl = made[1], made[2]
    P = PageGraphic(width=page.rect.width, height=page.rect.height, music_fonts=musfonts)
    slant, flat, ticks = read_shapes(page, P)
    hl, vl, beams, arcs = P.hlines, P.vlines, P.beams, P.arcs
    breves, used = drawn_breves(hl, vl, mus, fnt)
    if breves:
        mus, glyphs = mus + breves, glyphs + breves
        hl, vl = [l for l in hl if l not in used], [l for l in vl if l not in used]
        flat = [f for f in flat if not any(abs(f[0].y - g.y) < g.size and g.bbox[0] - 1 < f[2].x0
                                           and f[2].x1 < g.bbox[2] + 1 for g in breves)]
        # (a dash typed inside the shape is part of its drawing)
        texts = [t for t in texts if t.text.strip(' -') or not all(
            any(g.bbox[0] - 1 < x and xe < g.bbox[2] + 1 and abs(t.y - g.y) < 0.25 * g.size for g in breves)
            for c, x, xe in t.chars if c.strip())]
    mus, vl = drawn_tempo_notes(mus, texts, vl, fnt)
    # a horizontal bracket half drawn alone, with its hook (a short vertical line) touching one of its ends
    for a, b, r in flat:
        if any(abs(t[0].x - e.x) < 0.5 and min(abs(t[0].y - e.y), abs(t[1].y - e.y)) < 0.5
               for t in ticks for e in (a, b)):
            P.hooks.append(r)
    if fnt.STROKED_ARCS:
        sa = stroked_arcs(common.page_drawings(page))
        arcs += sa
        # (a tie's body may be filled too, a rectangle along a stroked piece, end to end: not a beam)
        beams = [b for b in beams if not any(abs(r.x0 - b.x0) < 1 and abs(r.x1 - b.x1) < 1
                                             and r.y0 - 1 <= b.y0 and b.y1 <= r.y1 + 1 for a in sa for r in a.pieces)]
    arcs = dashed_arcs(arcs)
    hl += hyphens
    hb, hl = hairline_beams(hl, slant)
    beams = merge_beam_pieces(beams + hb)
    P.slants = merge_slants(P.slants)
    hl, vl = merge_hairlines(hl), [(x, y0, y1, w) for y0, y1, x, w in merge_hairlines([(y0, y1, x, w) for x, y0, y1, w in vl])]
    if ghl or gvl:
        hl += merge_collinear(ghl)
        vl += [(x, y0, y1, w) for y0, y1, x, w in merge_collinear([(y0, y1, x, w) for x, y0, y1, w in gvl])]
    P.symbols, P.glyphs, P.texts = mus, glyphs, texts
    P.hlines, P.vlines = [HLine(*l) for l in hl], [VLine(*l) for l in vl]
    P.beams, P.arcs = beams, arcs
    return P


TEMPO_VALUES = ('quarter', 'eighth', '16th')  # of a black head with a stem, by its flags


def drawn_tempo_notes(mus, texts, vl, fnt):
    """The notes of a tempo mark drawn as those of the staff: a notehead, its stem a line (LilyPond: "q = 60"). What tells them is
    the text with the '=' beside them, on their line. Each becomes a text, as `metronome_notes` makes of a symbol.
    Returns the other symbols, the other lines. In sizes of the text: the head is 0 to 0.31 above the text's baseline, right
    before it (0 to 0.05; a flag or a dot between them) or right after its '='."""
    equals = [t for t in texts if re.match(r'\s*=', t.text)]
    chars = {v: c for c, v in reversed(fnt.MET_NOTES.items())}
    if not equals or not chars:
        return mus, vl
    sizes = collections.Counter(round(g.size, 1) for g in mus if g.c in fnt.NOTEHEADS)
    staff_size = sizes.most_common(1)[0][0] if sizes else 0
    gone, lines = set(), set()
    for h in [g for g in mus if g.c in fnt.NOTEHEADS and abs(g.size - staff_size) > 0.1]:
        w = h.bbox[2] - h.bbox[0]
        stem = next((v for v in vl if abs(v[0] - h.bbox[2]) < 0.15 * w and v[1] < h.y - 1.5 * w and abs(v[2] - h.y) < 0.4 * w), None)
        # (its own flag and dots: of its size, at the stem, right after the head)
        own = [g for g in mus if g is not h and abs(g.size - h.size) < 0.1 and (
            stem and g.c in fnt.FLAGS and abs(g.x - stem[0]) < 0.2 * w and g.y < h.y
            or g.c == fnt.DOT and 0 < g.x - h.bbox[2] < w and abs(g.y - h.y) < 0.5 * w)]
        end = max([h.bbox[2]] + [g.bbox[2] for g in own])
        mark = next((t for t in equals if -0.5 * t.size < h.y - t.y < 0.2 * t.size and (
            -0.2 * t.size < t.x0 - end < 0.5 * t.size
            or not t.text.strip(' =') and -0.2 * t.size < h.x - t.x1 < 0.5 * t.size)), None)
        kind = fnt.NOTEHEADS[h.c]
        if mark is None or (kind in ('half', 'black')) != (stem is not None):
            continue
        flags = sum(fnt.FLAGS[g.c] for g in own if g.c in fnt.FLAGS)
        value = kind if kind != 'black' else TEMPO_VALUES[flags] if flags < len(TEMPO_VALUES) else None
        if value not in chars:
            continue
        text = chars[value] + fnt.MET_DOT * sum(g.c == fnt.DOT for g in own)
        texts.append(Text(font=h.font, size=round(h.size, 1), text=text, x0=h.bbox[0], x1=end, y=mark.y, flags=0,
                          chars=[(c, h.x, end) for c in text], music=True))
        gone |= {id(h)} | {id(g) for g in own}
        if stem:
            lines.add(stem)
    return [g for g in mus if id(g) not in gone], [v for v in vl if v not in lines]


def drawn_breves(hl, vl, mus, fnt):
    """Breves drawn with lines, |=|, not with the music font (a Capella score's final notes): two thick level bars, one
    above the other, between two thin vertical lines reaching beyond both (one may go on as a stem: two mirrored
    ones side by side are a final note). (their glyphs, as the font's breve; the lines they are made of).
    Proportions in the distance between the bars, a little under a staff space."""
    char = next((c for c, kind in fnt.NOTEHEADS.items() if kind == 'breve'), None)
    heads = [g for g in mus if g.c in fnt.NOTEHEADS]
    if char is None or not heads:
        return [], set()
    out, used = [], set()
    bars = sorted((l for l in hl if l[3] > 0.5 and l[1] - l[0] < 30), key=lambda l: l[2])
    for i, a in enumerate(bars):
        for b in bars[i + 1:]:
            gap = b[2] - a[2]
            if gap > a[1] - a[0]:
                break
            if not (1.5 * gap < a[1] - a[0] < 3.5 * gap and abs(a[3] - b[3]) < 0.1 * a[3] and a[3] < 0.6 * gap
                    and abs(a[0] - b[0]) < 0.1 * gap and abs(a[1] - b[1]) < 0.1 * gap):
                continue
            sides = [[v for v in vl if abs(v[0] - x) < 0.15 * gap and v[3] < 0.5 * a[3]
                      and 0.3 * gap < a[2] - v[1] and 0.3 * gap < v[2] - b[2] and v[2] - v[1] < 8 * gap]
                     for x in (min(a[0], b[0]), max(a[1], b[1]))]
            if not all(sides):
                continue
            x0, x1, y = sides[0][0][0], sides[1][0][0], (a[2] + b[2]) / 2
            like = min(heads, key=lambda g: abs(g.y - y) + 0.1 * abs(g.x - x0))  # (its staff's size)
            out.append(Glyph(char, x0, y, like.size, like.font, (x0, y - like.size / 2, x1, y + like.size / 2)))
            used.update([a, b], *sides)
    return out, used


def merge_beam_pieces(beams):
    """Beams drawn as one piece per pair of stems (NoteWorthy: a beam over three notes is two polygons meeting at
    the middle stem): pieces meeting end to end, with the same height there and the same slope, are one beam.
    Otherwise the middle note counts the beam twice (it ends there and starts again)."""
    def edge(r, x):
        ys = r._ys_at(x)
        return (min(ys), max(ys)) if ys else (r.y0, r.y1)

    def slope(r):
        (t0, _), (t1, _) = edge(r, r.x0), edge(r, r.x1)
        return (t1 - t0) / max(0.01, r.x1 - r.x0)
    beams = sorted(beams, key=lambda r: r.x0)
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(beams):
            for j, b in enumerate(beams):
                if i == j or abs(b.x0 - a.x1) > 0.6 or a.x1 - a.x0 < 1 or b.x1 - b.x0 < 1:
                    continue
                (at, ab), (bt, bb) = edge(a, a.x1), edge(b, b.x0)
                th = max(ab - at, bb - bt, 0.1)
                if abs(at - bt) < 0.25 * th and abs(ab - bb) < 0.25 * th and abs(slope(a) - slope(b)) < 0.05:
                    (t0, b0), (t1, b1) = edge(a, a.x0), edge(b, b.x1)
                    pts = [(a.x0, t0), (b.x1, t1), (b.x1, b1), (a.x0, b0)]
                    m = Beam(pymupdf.Rect(a.x0, min(t0, t1, a.y0, b.y0), b.x1, max(b0, b1, a.y1, b.y1)), pts)
                    beams = [r for k, r in enumerate(beams) if k not in (i, j)] + [m]
                    changed = True
                    break
            if changed:
                break
    return beams


def hairline_beams(hl, slant):
    """(beams, hl): beams drawn as bundles of parallel hairlines (horizontal ones in `hl`, slanted ones in
    `slant`: (x0, y0, x1, y1, width)), at least 1 pt thick, as polygons; the other horizontal lines."""
    segs = [(x0, y, x1, y, w) for x0, x1, y, w in hl if w < HAIRLINE] + slant
    beams, used = [], set()
    for ss in by_extent(segs, lambda s: s[0], lambda s: s[2], lambda s: s[3] - s[1]):
        ss.sort(key=lambda s_: s_[1])
        run = [ss[0]]
        for s_ in ss[1:] + [None]:
            if s_ is not None and s_[1] - run[-1][1] <= 1.5 * max(s_[4], run[-1][4]) + 1e-3:
                run.append(s_)
                continue
            w = run[0][4] / 2
            if run[-1][1] - run[0][1] + 2 * w >= 1:
                a, b = run[0], run[-1]
                pts = [(a[0], a[1] - w), (a[2], a[3] - w), (b[2], b[3] + w), (b[0], b[1] + w)]
                beams.append(Beam(pymupdf.Rect(min(a[0], b[0]), min(p[1] for p in pts), max(a[2], b[2]),
                                               max(p[1] for p in pts)), pts))
                used.update(id(r) for r in run)
            run = [s_]
    return beams, [l for l in hl if l[3] >= HAIRLINE] + \
        [(s_[0], s_[2], s_[1], s_[4]) for s_ in segs if s_[1] == s_[3] and id(s_) not in used]


def bar_contours(ops):
    """The contours of a glyph's outline (page coordinates) that are thin axis-aligned bars: [(x0, y0, x1, y1)], or
    None when any contour is something else (a glyph drawing more than lines)."""
    from .fonts.shapes import _contours
    out = []
    for poly in _contours(ops):
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        thin, long_ = sorted((x1 - x0, y1 - y0))
        tol = 0.02 * long_ + 0.02
        # (every point on the box's outline: a rectangle; at least 4 times as long as thick)
        if long_ < 4 * max(thin, 0.01) or not all(min(abs(x - x0), abs(x - x1), abs(y - y0), abs(y - y1)) < tol
                                                  for x, y in poly):
            return None
        out.append((x0, y0, x1, y1))
    return out or None


def glyph_lines(page, glyphs, fnt):
    """Lines drawn by glyphs (`LINE_GLYPHS`: Encore's staff lines, stems, barlines), from their ink (the embedded font
    program, `fonts.outlines`): (ids of the glyphs read as lines, horizontal lines [(x0, x1, y, width)], vertical
    lines [(x, y0, y1, width)]). A glyph whose ink isn't thin bars only, or can't be read, stays a glyph."""
    if not glyphs:
        return set(), [], []
    from .fonts import outlines
    outs = outlines.char_outlines(page.parent, page)
    done, hl, vl = set(), [], []
    for g in glyphs:
        # (the character's own outline: another glyph may share its origin, a notehead its stem piece's)
        name = g.font.split('+')[-1]
        o = next((o for dx in (-0.1, 0, 0.1) for dy in (-0.1, 0, 0.1)
                  for c, o in outs.get((name, round(g.x + dx, 1), round(g.y + dy, 1)), [])
                  if (fnt.decode(c, g.font) if fnt.decode else c) == g.c), None)
        bars = bar_contours(o.ops) if o is not None and o.bbox else None
        if not bars:
            continue
        done.add(id(g))
        for x0, y0, x1, y1 in bars:
            if x1 - x0 > y1 - y0:
                hl.append((x0, x1, (y0 + y1) / 2, y1 - y0))
            else:
                vl.append(((x0 + x1) / 2, y0, y1, x1 - x0))
    return done, hl, vl


def merge_collinear(lines):
    """Lines (a0, a1, c, width) drawn in pieces end to end (glyphs: Encore's staff segments, stacked stem pieces,
    barline pieces down a system): pieces on one line (c within 0.05 pt), of one width (within 0.05 pt), touching or
    overlapping (within 0.1 pt) are one line."""
    out = []
    for l in sorted(lines, key=lambda l: (round(l[2], 1), l[0])):
        m = out[-1] if out else None
        # (l[0] >= m[0]: not a line elsewhere on the page at nearly the same c, sorted in the group before)
        if m and abs(m[2] - l[2]) < 0.05 and abs(m[3] - l[3]) < 0.05 and m[0] - 0.1 <= l[0] <= m[1] + 0.1:
            out[-1] = (m[0], max(m[1], l[1]), m[2], m[3])
        else:
            out.append(l)
    return out


def by_extent(items, *keys):
    """Items grouped by `keys` (functions giving a coordinate), equal to within 0.1 pt (values rounded would set equal ones apart
    where they fall on either side of a limit)."""
    groups = [list(items)]
    for key in keys:
        out = []
        for g in groups:
            first = None
            for it in sorted(g, key=key):
                if first is None or key(it) - first > 0.1:
                    out.append([])
                    first = key(it)
                out[-1].append(it)
        groups = out
    return [g for g in groups if g]


def merge_hairlines(lines):
    """Lines (a0, a1, c, width) with bundles of hairlines merged: a PostScript driver (Finale 2002 through
    PScript5 and Distiller) draws each thick line as parallel hairlines one device pixel apart (0.06 pt),
    possibly split over several paths. A bundle (same extent, each line touching the next) becomes one
    line at its centre, as wide as the bundle."""
    out = [l for l in lines if l[3] >= HAIRLINE]
    for ls in by_extent([l for l in lines if l[3] < HAIRLINE], lambda l: l[0], lambda l: l[1]):
        ls.sort(key=lambda l: l[2])
        run = [ls[0]]
        for l in ls[1:] + [None]:
            if l is not None and l[2] - run[-1][2] <= 1.5 * max(l[3], run[-1][3]) + 1e-3:
                run.append(l)
                continue
            if len(run) == 1:
                out.append(run[0])
            else:
                lo, hi = run[0][2], run[-1][2]
                out.append((min(r[0] for r in run), max(r[1] for r in run), (lo + hi) / 2, hi - lo + run[0][3]))
            run = [l]
    return out


def music_fonts(glyphs, fnt):
    """The fonts of a page's glyphs that are music fonts: the main one (`music_font`), the profile's `extra_fonts`,
    with `music_fonts_by_heads` every font with that many noteheads, and the font of symbols set as text."""
    # (font names compared without a subset prefix, 'ABCDEF+OpusSpecialStd')
    out = {music_font(glyphs, fnt)} | {g.font for g in glyphs if g.font.split('+')[-1] in fnt.extra_fonts}
    if fnt.music_fonts_by_heads:
        # every font with noteheads is a music font (Capella: one subset font per staff size)
        heads = collections.Counter(g.font for g in glyphs if g.c in fnt.NOTEHEADS)
        out |= {f for f, n in heads.items() if n >= fnt.music_fonts_by_heads}
    # a font holding nothing but staff symbols of the profile in Unicode's private use area (SMuFL): a music font too
    # (MuseScore 3.6 sets its breath marks in Bravura, the rest in Leland, and its dynamics in LelandText, with the
    # metronome notes: those are made texts again by `read_page`); a text font never draws from that area, and
    # LelandText's metronome notes otherwise come with their '=' and number
    from .fonts import tables  # (here: the font modules import this one)
    staff_chars = tables.known(fnt, tables.STAFF_ROLES) | set(fnt.MET_NOTES)
    by_font = collections.defaultdict(set)
    for g in glyphs:
        by_font[g.font].add(g.c)
    out |= {f for f, cs in by_font.items()
            if all(len(c) == 1 and 0xE000 <= ord(c) <= 0xF8FF and c in staff_chars for c in cs)}
    out.add(fnt.TEXT_SYMBOL_FONT)
    return out


def music_font(glyphs, fnt):
    """The font holding the noteheads/clefs. Some fonts' clefs are plain letters (Capella: 'A', 'E'), so
    without any notehead a font holding clefs is the music font only if most of its glyphs are music
    symbols of the profile: not a text font with an 'A' in the title (e.g. a music font re-encoded by
    the PDF printer, whose own glyphs aren't recognised)."""
    cnt = collections.Counter(g.font for g in glyphs if g.c in fnt.NOTEHEADS or g.c in fnt.CLEFS)
    if fnt.LINE_GLYPHS:
        # (the font drawing the staves: a page of few notes and much text, whose letters include 'w' and '?', the
        # whole note and the bass clef of the Sonata layout, had made the lyrics' font the music font)
        lines = collections.Counter(g.font for g in glyphs if g.c and g.c in fnt.LINE_GLYPHS)
        if lines:
            return lines.most_common(1)[0][0]
    if not cnt:
        return None
    if not any(g.c in fnt.NOTEHEADS for g in glyphs):
        from .fonts import tables
        known = tables.known(fnt, ('rest', 'clef', 'accidental', 'flag', 'time_digit', 'dot', 'clef8'))
        total = collections.Counter(g.font for g in glyphs if g.c.strip())
        ours = collections.Counter(g.font for g in glyphs if g.c in known)
        cnt = collections.Counter({f: n for f, n in cnt.items() if ours[f] > total[f] / 2})
        if not cnt:
            return None
    return cnt.most_common(1)[0][0]


def merge_slants(slants):
    """Slanted strokes (x0, y0, x1, y1) with the bundles of hairlines joined: a PostScript driver draws a thick line as
    parallel ones a device pixel apart (see `merge_hairlines`; a hairpin was read four times). Strokes of one extent less
    than 0.3 pt apart are one, at their middle."""
    out = []
    for ss in by_extent(slants, lambda s: s[0], lambda s: s[2], lambda s: s[3] - s[1]):
        ss.sort(key=lambda s: s[1])
        run = [ss[0]]
        for s in ss[1:] + [None]:
            if s is not None and s[1] - run[-1][1] < 0.3:
                run.append(s)
                continue
            out.append(tuple(sum(c) / len(run) for c in zip(*run)) if len(run) > 1 else run[0])
            run = [s]
    return out


def read_hairpins(slants, u=1.0):
    """Hairpins: two long, slightly slanted stroked segments sharing one end (the tip), among the page's
    slanted strokes (`PageGraphic.slants`). Tip on the left = crescendo, on the right = diminuendo.
    Returns a list of (x_left, x_right, y_tip, kind)."""
    Point = collections.namedtuple('Point', 'x y')
    segs = [(Point(x0, y0), Point(x1, y1)) for x0, y0, x1, y1 in slants
            if abs(x1 - x0) > 15 * u and 0.5 * u < abs(y1 - y0) < abs(x1 - x0) / 4]
    out, used = [], set()
    for i, (a1, b1) in enumerate(segs):
        for j in range(i + 1, len(segs)):
            if i in used or j in used:
                continue
            a2, b2 = segs[j]
            tip = next((p for p in (a1, b1) for q in (a2, b2) if abs(p.x - q.x) < 0.5 * u and abs(p.y - q.y) < 0.5 * u), None)
            if tip is None:
                continue
            e1 = b1 if tip is a1 else a1
            e2 = b2 if (abs(a2.x - tip.x) < 0.5 * u and abs(a2.y - tip.y) < 0.5 * u) else a2
            if abs(e1.x - e2.x) > 1.5 * u or abs(e1.y - e2.y) < 2 * u:
                continue  # open ends must be vertically aligned and apart
            used.update((i, j))
            kind = 'crescendo' if tip.x < e1.x else 'diminuendo'
            out.append((min(tip.x, e1.x), max(tip.x, e1.x), tip.y, kind))
    return out
