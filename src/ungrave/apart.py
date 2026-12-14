"""A coda set apart: the staves stop, and after a gap start again on the same line, with their clefs and the coda sign
(MuseScore 4 by itself, other programs on request).

What stands after the gap is a system of its own for the reading: it is moved below the rest of its line before the page is
laid out, the lines under it with it (`move_codas`); `printed_y` is where a height was on the page."""
import pymupdf

from .jumps import CODA, CODA_WORD, SIGNS


def _moved(obj, dy):
    """A drawn thing `dy` lower: changed, or a new one if it can't be."""
    if hasattr(obj, '_replace'):  # (HLine, VLine)
        return obj._replace(y=obj.y + dy) if hasattr(obj, 'y') else obj._replace(y0=obj.y0 + dy, y1=obj.y1 + dy)
    if isinstance(obj, pymupdf.Rect):
        return obj + (0, dy, 0, dy)
    if isinstance(obj, tuple):  # (x0, x1, y) of a dashed line, (x0, y0, x1, y1) of a stroke
        return (*obj[:2], obj[2] + dy) if len(obj) == 3 else (obj[0], obj[1] + dy, obj[2], obj[3] + dy, *obj[4:])
    for name in ('y', 'top', 'y0', 'y1', 'ya', 'yb'):
        if getattr(obj, name, None) is not None:
            setattr(obj, name, getattr(obj, name) + dy)
    if hasattr(obj, 'bbox'):
        x0, y0, x1, y1 = obj.bbox
        obj.bbox = (x0, y0 + dy, x1, y1 + dy)
    if hasattr(obj, 'rect'):
        obj.rect = pymupdf.Rect(obj.rect) + (0, dy, 0, dy)
    if hasattr(obj, 'pieces'):
        obj.pieces = [pymupdf.Rect(r) + (0, dy, 0, dy) for r in obj.pieces]
    if hasattr(obj, 'pts'):
        obj.pts = [(p[0], p[1] + dy) for p in obj.pts]
    return obj


def _middle(obj):
    """(x, y) about the middle of a drawn thing (a text's or a symbol's start and baseline)."""
    if hasattr(obj, 'width') and hasattr(obj, 'x') and hasattr(obj, 'y0'):  # VLine
        return obj.x, (obj.y0 + obj.y1) / 2
    if hasattr(obj, 'width') and hasattr(obj, 'y'):  # HLine
        return (obj.x0 + obj.x1) / 2, obj.y
    if isinstance(obj, tuple):
        return ((obj[0] + obj[1]) / 2, obj[2]) if len(obj) == 3 else ((obj[0] + obj[2]) / 2, (obj[1] + obj[3]) / 2)
    if hasattr(obj, 'bbox'):
        return obj.x, obj.y
    if hasattr(obj, 'size'):
        return obj.x0, obj.y
    if hasattr(obj, 'xa'):
        return (obj.xa + obj.xb) / 2, (obj.ya + obj.yb) / 2
    return (obj.x0 + obj.x1) / 2, (obj.y0 + obj.y1) / 2


LISTS = ('symbols', 'glyphs', 'texts', 'hlines', 'vlines', 'beams', 'arcs', 'boxes', 'hooks', 'squares', 'dashed', 'vdashed',
         'strokes', 'slants')


def find_gap(P, fnt, staves):
    """The first line of a page whose staves stop for a coda: (x of the middle of the gap, top and bottom of the line, the staves
    after it), or None. A coda sign, or "Coda", stands at the new start: else the short staff at the left is an
    incipit."""
    signs = [(g.bbox[0], g.bbox[2], g.y) for g in P.symbols if g.c and g.c in fnt.CODA]
    signs += [(t.x0, t.x1, t.y) for t in P.texts
              if CODA_WORD.match(t.text) or any(SIGNS.get(c) == CODA for c in t.text)]
    if not signs:
        return None
    pairs = [(a, b) for b in staves for a in staves if abs(a.yb - b.yb) < 0.5 and 2 * a.sp < b.x0 - a.x1]
    for a, b in pairs:
        if not any(a.x1 - a.sp < (x0 + x1) / 2 < b.x0 + 6 * b.sp and b.top - 10 * b.sp < y < b.yb for x0, x1, y in signs):
            continue
        # (the other staves of the system: those with the same gap right under)
        rows = [a, *(c for c, d in pairs if c.yb > a.yb and abs(c.x1 - a.x1) < 1 and abs(d.x0 - b.x0) < 1)]
        line = [rows[0]]
        others = sorted({s.yb for s in staves})
        for c in sorted(rows[1:], key=lambda s: s.yb):
            if any(line[-1].yb + 0.5 < y < c.yb - 0.5 for y in others):
                break  # (a line between them without the gap)
            line.append(c)
        above = [s.yb for s in staves if s.yb < a.top]
        below = [s.top for s in staves if s.top > line[-1].yb]
        lo = (max(above) + a.top) / 2 if above else a.top - 14 * a.sp
        hi = (line[-1].yb + min(below)) / 2 if below else line[-1].yb + 14 * a.sp
        return (a.x1 + b.x0) / 2, lo, hi
    return None


def move_codas(P, fnt, find_staves):
    """Moves each coda set apart on a page under what stands before it on its line. Sets `P.moved`: [(height from which all is
    moved, as moved, by how much)]. Returns the page's staves."""
    staves = find_staves(P.hlines, P.vlines)
    for _ in range(len(staves)):
        gap = find_gap(P, fnt, staves)
        if gap is None:
            break
        mid, lo, hi = gap
        dy, done = P.height, set()
        for name in LISTS:
            out = []
            for obj in getattr(P, name):
                x, y = _middle(obj)
                if id(obj) in done:
                    pass  # (a glyph is in two lists)
                elif y >= hi or (x > mid and y >= lo):
                    obj = _moved(obj, dy)
                    if hasattr(obj, 'bbox'):
                        done.add(id(obj))
                out.append(obj)
            getattr(P, name)[:] = out
        P.moved.append((lo + dy, dy, hi + dy))
        staves = find_staves(P.hlines, P.vlines)
    return staves


def printed_y(P, y):
    """Where the height `y` of a laid out page is on the printed one."""
    for lo, dy, _ in reversed(P.moved):
        if y >= lo:
            y -= dy
    return y


def is_apart(P, y):
    """Whether what stands at `y` is a coda moved off the line before it."""
    for lo, dy, hi in reversed(P.moved):
        if lo <= y < hi:
            return True
        if y >= hi:
            y -= dy
    return False
