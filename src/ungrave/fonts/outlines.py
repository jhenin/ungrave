"""Glyph outlines: the shape a font character actually draws, from the font program embedded in the PDF.

A PDF's text boxes are as tall as a line of the font (a flag's box covers its whole note), so the ink of a
glyph is read from the embedded font program instead (TrueType `glyf`, CFF charstrings; read with fontTools
when it is installed), placed with the character's origin and size from `page.get_texttrace()`. Vectors
only: used by `ungrave-glyphs` (shape hints, the context sheet), never by the conversion.
"""
import collections
import io
import logging

try:
    from fontTools.pens.basePen import BasePen
except ImportError:  # (fontTools is a development dependency)
    BasePen = object


class _Pen(BasePen):
    """Records a glyph's contours as ('m', p) / ('l', p) / ('c', p1, p2, p3) in glyph units (quadratic curves
    made cubic)."""
    def __init__(self, glyphset=None):
        super().__init__(glyphset)
        self.ops = []

    def _moveTo(self, p):
        self.ops.append(('m', p))

    def _lineTo(self, p):
        self.ops.append(('l', p))

    def _curveToOne(self, p1, p2, p3):
        self.ops.append(('c', p1, p2, p3))

    def _qCurveToOne(self, p1, p2):
        p0 = self._getCurrentPoint()
        c1 = (p0[0] + 2 / 3 * (p1[0] - p0[0]), p0[1] + 2 / 3 * (p1[1] - p0[1]))
        c2 = (p2[0] + 2 / 3 * (p1[0] - p2[0]), p2[1] + 2 / 3 * (p1[1] - p2[1]))
        self.ops.append(('c', c1, c2, p2))

    def _closePath(self):
        self.ops.append(('z',))


class _Program:
    """An embedded font program: `ops(gid)` -> its outline in em units (1 = the font size), or None."""
    def __init__(self, buf, ext):
        self.ops_of = None
        self.advance_of = None
        self.cache = {}
        if ext in ('ttf', 'otf'):
            from fontTools.ttLib import TTFont
            f = TTFont(io.BytesIO(buf), lazy=True)
            upm = f['head'].unitsPerEm
            order = f.getGlyphOrder()
            self.advance_of = lambda gid: f['hmtx'][order[gid]][0] / upm
            if 'glyf' in f:
                glyf = f['glyf']  # (read directly: subsets often have a truncated hmtx)

                def ops(gid):
                    pen = _Pen()
                    glyf[order[gid]].draw(pen, glyf)
                    return pen.ops
            elif 'CFF ' in f:
                cff = f['CFF '].cff
                top = cff[cff.fontNames[0]]

                def ops(gid):
                    pen = _Pen()
                    top.CharStrings[order[gid]].draw(pen)
                    return pen.ops
            else:
                return
            self.scale = 1 / upm
        elif ext == 'cff':
            from fontTools.cffLib import CFFFontSet
            cs = CFFFontSet()
            cs.decompile(io.BytesIO(buf), None)
            top = cs[cs.fontNames[0]]
            charset = top.charset
            self.scale = getattr(top, 'FontMatrix', [0.001])[0]

            def ops(gid):
                pen = _Pen()
                top.CharStrings[charset[gid]].draw(pen)
                return pen.ops
        else:
            return
        self.ops_of = ops

    def advance(self, gid):
        """The glyph's advance width in em units, or None (not known)."""
        try:
            return self.advance_of(gid) if self.advance_of else None
        except Exception:
            return None

    def ops(self, gid):
        if self.ops_of is None:
            return None
        if gid not in self.cache:
            try:
                self.cache[gid] = [(o[0],) + tuple((x * self.scale, y * self.scale) for x, y in o[1:])
                                   for o in self.ops_of(gid)]
            except Exception:
                self.cache[gid] = None
        return self.cache[gid]


def _program(doc, xref):
    """The font program of font `xref` in `doc` (cached with the document: an id() would be reused by a later one)."""
    logging.getLogger('fontTools').setLevel(logging.ERROR)  # (subsets' odd timestamps, tables...)
    progs = getattr(doc, '_ungrave_programs', None)
    if progs is None:
        progs = {}
        try:
            doc._ungrave_programs = progs  # {xref: _Program or None}
        except AttributeError:  # (not cached)
            pass
    if xref not in progs:
        prog = None
        try:
            _, ext, _, buf = doc.extract_font(xref)
            if buf and BasePen is not object:
                prog = _Program(buf, ext)
        except Exception:
            prog = None
        progs[xref] = prog
    return progs[xref]


class Outline:
    """A glyph as drawn on the page: `ops` in page coordinates (('m', p), ('l', p), ('c', p1, p2, p3), ('z',)),
    `bbox` (x0, y0, x1, y1) of its ink (None: it draws nothing), `glyph` (font program, glyph number)."""
    def __init__(self, ops, glyph=None):
        self.ops = ops
        self.glyph = glyph
        pts = [p for o in ops for p in o[1:]]
        self.bbox = (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts),
                     max(y for _, y in pts)) if pts else None


def _traced(doc, page):
    """(font name without subset prefix, program, gid, origin, size, direction) of each character of the page whose
    font program is embedded and readable. Two embedded fonts may have one name (subsets of one font): the
    character's is the one whose glyph is as wide as the character's box (texttrace names fonts, not objects)."""
    progs, full = {}, {}
    for xref, _, _, name, _, _ in page.get_fonts():
        prog = _program(doc, xref)
        if prog is not None and prog.ops_of is not None:
            progs.setdefault(name.split('+')[-1], []).append(prog)
            full.setdefault(name, []).append(prog)
    for sp in page.get_texttrace():
        fname = (sp.get('font') or '').split('+')[-1]
        # (the subset's own name first: a PDF may embed many subsets of one font, each under its own prefix)
        cands = full.get(sp.get('font') or '') or progs.get(fname)
        if not cands or sp.get('wmode'):
            continue
        size = sp['size']
        for ucs, gid, origin, bbox in sp['chars']:
            prog = cands[0]
            if len(cands) > 1:
                w = (bbox[2] - bbox[0]) / size if size else None
                fit = [p for p in cands if w is not None and p.advance(gid) is not None
                       and abs(p.advance(gid) - w) < 0.003]
                if not fit or (len(fit) > 1 and any(p.ops(gid) != fit[0].ops(gid) for p in fit[1:])):
                    continue  # (which font's glyph it is can't be told: they draw it differently)
                prog = fit[0]
            yield fname, prog, gid, origin, size, sp.get('dir', (1, 0)), ucs


def page_outlines(doc, page):
    """{(font name without subset prefix, x, y of the origin rounded to 0.1 pt): Outline} for the characters of
    the page whose font program is embedded and readable ({} without fontTools)."""
    if BasePen is object:
        return {}
    out = {}
    for fname, prog, gid, (ox, oy), size, (cos, sin), _ in _traced(doc, page):
        o = _placed(prog, gid, ox, oy, size, cos, sin)
        if o is not None:
            out[(fname, round(ox, 1), round(oy, 1))] = o
    return out


def _placed(prog, gid, ox, oy, size, cos, sin):
    ops = prog.ops(gid)
    if ops is None:
        return None

    def place(p):
        # glyph space (y up) -> page space (y down), turned by the text direction
        gx, gy = p[0] * size, p[1] * size
        return (ox + gx * cos + gy * sin, oy + gx * sin - gy * cos)
    return Outline([(o[0],) + tuple(place(p) for p in o[1:]) for o in ops], (prog, gid))


def char_outlines(doc, page):
    """{(font name without subset prefix, x, y rounded to 0.1 pt): [(character, Outline)]}: every character drawn
    at each origin (several glyphs may share one: Encore draws a stem piece at its notehead's origin)."""
    if BasePen is object:
        return {}
    out = collections.defaultdict(list)
    for fname, prog, gid, (ox, oy), size, (cos, sin), ucs in _traced(doc, page):
        o = _placed(prog, gid, ox, oy, size, cos, sin)
        if o is not None:
            out[(fname, round(ox, 1), round(oy, 1))].append((chr(ucs) if ucs >= 0 else '', o))
    return out


def page_glyphs(doc, page):
    """{(font name without subset prefix, x, y of the origin rounded to 0.1 pt): (program, gid)} for the characters
    of the page whose font program is embedded and readable: `program.ops(gid)` is the glyph's outline in em units
    (y up, origin at the character's origin). Keyed like `page_outlines`, for `find`; upright text only."""
    if BasePen is object:
        return {}
    return {(fname, round(ox, 1), round(oy, 1)): (prog, gid)
            for fname, prog, gid, (ox, oy), _, d, _u in _traced(doc, page) if tuple(d) == (1, 0)}


def find(outs, font, x, y, tol=0.3):
    """The Outline in `page_outlines(...)` of font `font` with its origin within `tol` pt of (x, y), or None
    (texttrace and rawdict may round origins differently)."""
    o = outs.get((font, round(x, 1), round(y, 1)))
    if o is not None:
        return o
    for dx in (-0.2, -0.1, 0, 0.1, 0.2):
        for dy in (-0.2, -0.1, 0, 0.1, 0.2):
            o = outs.get((font, round(x + dx, 1), round(y + dy, 1)))
            if o is not None:
                return o
    return None


def draw(shape, ops, to):
    """Draw outline `ops` on a PyMuPDF Shape, each point mapped by `to` (page -> target coordinates); the
    caller fills it (`shape.finish(fill=..., even_odd=False)`)."""
    start = cur = None
    for o in ops:
        if o[0] == 'm':
            if cur is not None and start is not None and cur != start:
                shape.draw_line(cur, start)
            start = cur = to(o[1])
        elif o[0] == 'l':
            p = to(o[1])
            shape.draw_line(cur, p)
            cur = p
        elif o[0] == 'c':
            p1, p2, p3 = (to(p) for p in o[1:])
            shape.draw_bezier(cur, p1, p2, p3)
            cur = p3
        elif o[0] == 'z' and cur is not None and start is not None:
            if cur != start:
                shape.draw_line(cur, start)
            cur = start
