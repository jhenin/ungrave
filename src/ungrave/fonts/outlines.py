"""Glyph outlines: the shape a font character actually draws, from the font program embedded in the PDF.

A PDF's text boxes are as tall as a line of the font (a flag's box covers its whole note), so the ink of a
glyph is read from the embedded font program instead (TrueType `glyf`, CFF charstrings; read with fontTools
when it is installed), placed with the character's origin and size from `page.get_texttrace()`. Vectors
only: used by `ungrave-glyphs` (shape hints, the context sheet), never by the conversion.
"""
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
        self.cache = {}
        if ext in ('ttf', 'otf'):
            from fontTools.ttLib import TTFont
            f = TTFont(io.BytesIO(buf), lazy=True)
            upm = f['head'].unitsPerEm
            order = f.getGlyphOrder()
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


_PROGRAMS = {}


def _program(doc, xref):
    logging.getLogger('fontTools').setLevel(logging.ERROR)  # (subsets' odd timestamps, tables...)
    key = (id(doc), xref)
    if key not in _PROGRAMS:
        prog = None
        try:
            _, ext, _, buf = doc.extract_font(xref)
            if buf and BasePen is not object:
                prog = _Program(buf, ext)
        except Exception:
            prog = None
        _PROGRAMS[key] = prog
    return _PROGRAMS[key]


class Outline:
    """A glyph as drawn on the page: `ops` in page coordinates (('m', p), ('l', p), ('c', p1, p2, p3), ('z',)),
    `bbox` (x0, y0, x1, y1) of its ink (None: it draws nothing)."""
    def __init__(self, ops):
        self.ops = ops
        pts = [p for o in ops for p in o[1:]]
        self.bbox = (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts),
                     max(y for _, y in pts)) if pts else None


def page_outlines(doc, page):
    """{(font name without subset prefix, x, y of the origin rounded to 0.1 pt): Outline} for the characters of
    the page whose font program is embedded and readable ({} without fontTools)."""
    if BasePen is object:
        return {}
    xrefs = {}
    for xref, _, _, name, _, _ in page.get_fonts():
        xrefs.setdefault(name.split('+')[-1], xref)
    out = {}
    for sp in page.get_texttrace():
        fname = (sp.get('font') or '').split('+')[-1]
        if fname not in xrefs or sp.get('wmode'):
            continue
        prog = _program(doc, xrefs[fname])
        if prog is None or prog.ops_of is None:
            continue
        size = sp['size']
        cos, sin = sp.get('dir', (1, 0))
        for _, gid, (ox, oy), _ in sp['chars']:
            ops = prog.ops(gid)
            if ops is None:
                continue

            def place(p):
                # glyph space (y up) -> page space (y down), turned by the text direction
                gx, gy = p[0] * size, p[1] * size
                return (ox + gx * cos + gy * sin, oy + gx * sin - gy * cos)
            out[(fname, round(ox, 1), round(oy, 1))] = Outline([(o[0],) + tuple(place(p) for p in o[1:]) for o in ops])
    return out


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
