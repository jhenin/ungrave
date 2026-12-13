"""Music-font characters recognised by their shapes, for a font whose codes say nothing.

Some PDF printers renumber the characters of the fonts they embed (1, 2, 3... in order of use: Capella printed through
the Windows PostScript driver and Ghostscript): the codes then mean nothing, but the glyphs' outlines, in the font
program embedded in the PDF, are still the font's own. A glyph's *signature* (`signature`) is its ink box in em units
around its origin and a coarse grid of where it is inked, not its outline: the same glyph of the same font has the
same signature at every size and in every subset.

The library (`library`) holds, for each font family, the signatures of its characters (keyed by the characters the
family's tables read, so a match decodes straight into them), one file per family like the tables: shipped in
`data/<family>.shapes.json` (beside the family's tables, `<family>.toml`), harvested from the test PDFs by
`scripts/harvest_shapes.py`, and learned from the user's own conversions into `<family>.shapes.json` in their data
folder (`learn`, run by `ungrave.convert` after each PDF it
read with a family: a family the user made, a new font taught through the wizard, gets its file at its first
conversion). `recognise` matches the characters of a PDF no table reads against it.
"""
import collections
import functools
import json
import logging
import pathlib

GRID = 16                # cells per side of the signature's grid
BOX_TOL = 0.01           # em: two signatures of one glyph have boxes this close...
GRID_TOL = 0.06          # ...and differ in at most this fraction of the grid's cells
PACKAGED = pathlib.Path(__file__).with_name('data')   # <family>.shapes.json
SUFFIX = '.shapes.json'
INVISIBLE = {' ', '\u00a0', '\u2002', '\u2003', '\u2009', ''}  # (renumbered fonts use codes 9-13 for glyphs)

log = logging.getLogger(__name__)


# ---------- signatures ----------

def _contours(ops):
    """Closed polygons (lists of (x, y)) of an outline's ops, curves flattened."""
    out, cur = [], []
    for o in ops:
        if o[0] == 'm':
            if len(cur) > 2:
                out.append(cur)
            cur = [o[1]]
        elif o[0] == 'l':
            cur.append(o[1])
        elif o[0] == 'c' and cur:
            (x0, y0), (x1, y1), (x2, y2), (x3, y3) = cur[-1], o[1], o[2], o[3]
            for k in range(1, 9):
                t = k / 8
                a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                cur.append((a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
        elif o[0] == 'z':
            if len(cur) > 2:
                out.append(cur)
            cur = []
    if len(cur) > 2:
        out.append(cur)
    return out


def signature(ops):
    """[x0, y0, x1, y1, grid] of an outline in em units (y up, around the origin): its ink box rounded to 0.001 em,
    and the grid of GRID x GRID cells over the box, a cell inked when its centre is inside the outline (nonzero
    winding), as hex. None for a glyph that draws nothing."""
    import numpy as np
    polys = _contours(ops or [])
    if not polys:
        return None
    pts = np.array([p for poly in polys for p in poly])
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    k = (np.arange(GRID) + 0.5) / GRID
    cx, cy = np.meshgrid(x0 + k * w, y1 - k * h)  # (rows from the top)
    cx, cy = cx.ravel(), cy.ravel()
    wind = np.zeros(cx.shape, dtype=int)
    for poly in polys:
        a = np.array(poly)
        b = np.roll(a, -1, axis=0)
        for (ax, ay), (bx, by) in zip(a, b):
            if ay == by:
                continue
            up = (ay <= cy) & (by > cy)
            down = (by <= cy) & (ay > cy)
            side = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
            wind += (up & (side > 0)).astype(int) - (down & (side < 0)).astype(int)
    bits = ''.join('1' if v else '0' for v in wind != 0)
    return [round(float(x0), 3), round(float(y0), 3), round(float(x1), 3), round(float(y1), 3),
            f'{int(bits, 2):0{GRID * GRID // 4}x}']


def distance(a, b):
    """(largest difference of the boxes in em, fraction of the grid's cells that differ) of two signatures."""
    box = max(abs(u - v) for u, v in zip(a[:4], b[:4]))
    cells = bin(int(a[4], 16) ^ int(b[4], 16)).count('1') / (GRID * GRID)
    return box, cells


def same(a, b):
    """Whether two signatures are one glyph."""
    box, cells = distance(a, b)
    return box <= BOX_TOL and cells <= GRID_TOL


# ---------- the library ----------

def user_folder():
    """The user's glyph data folder (their shapes files go beside their tables), or None (no user data)."""
    from . import tables
    return tables.USER


def _read(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf-8')) if path and pathlib.Path(path).exists() else {}
    except (OSError, ValueError) as e:
        log.warning('%s not read: %s', path, e)
        return {}


def read_folder(folder):
    """{family: {character: [signature, ...]}} of a folder's shapes files (`<family>.shapes.json`)."""
    if folder is None or not pathlib.Path(folder).is_dir():
        return {}
    return {p.name[:-len(SUFFIX)]: _read(p) for p in sorted(pathlib.Path(folder).glob('*' + SUFFIX))}


@functools.lru_cache(maxsize=None)
def library():
    """{family: {character: [signature, ...]}}: the packaged signatures with the user's learned ones."""
    lib = collections.defaultdict(lambda: collections.defaultdict(list))
    for folder in (PACKAGED, user_folder()):
        for fam, chars in read_folder(folder).items():
            for c, sigs in chars.items():
                for s in sigs:
                    if not any(same(s, t) for t in lib[fam][c]):
                        lib[fam][c].append(s)
    return {f: dict(cs) for f, cs in lib.items()}


def _register():
    from . import tables
    tables.CACHES.append(library)  # (`tables.clear` forgets it too)


_register()


def write(path, chars):
    """Write a family's shapes file ({character: [signature, ...]}): sorted, one character per line (stable for
    diffs)."""
    keys = sorted(chars)
    lines = ['{'] + [f'  {json.dumps(c, ensure_ascii=False)}: {json.dumps(sorted(chars[c]))}'
                     + (',' if j < len(keys) - 1 else '') for j, c in enumerate(keys)] + ['}']
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


# ---------- the characters of a PDF ----------

def font_chars(doc, pages=None, fnt=None):
    """{(font name, raw character): [count, signature or None]} of the PDF's characters (font names as rawdict gives
    them), the signature from each character's first occurrence whose font program is readable. With a profile
    `fnt`, only the characters of the fonts it reads as music fonts, made of characters the tables read (80% of their
    characters in the document: not a text font that set a page number where a page had no music), and with their
    decoded character as a third element."""
    from . import outlines, tables
    out = {}
    known = tables.known(fnt) if fnt is not None else set()
    ours, total = collections.Counter(), collections.Counter()
    for pno in (pages if pages is not None else range(len(doc))):
        page = doc[pno]
        chars = []
        for b in page.get_text('rawdict')['blocks']:
            for l in b.get('lines', []):
                for s in l['spans']:
                    for c in s['chars']:
                        if c['c'] not in INVISIBLE:
                            chars.append((s['font'], c['c'], c['origin'], c['bbox'], s['size']))
        if fnt is not None:
            from .. import vector
            glyphs = [vector.Glyph(fnt.decode(c, f) if fnt.decode else c, o[0], o[1], size, f, bb)
                      for f, c, o, bb, size in chars]
            musfonts = vector.music_fonts(glyphs, fnt)
            chars = [ch + (g.c,) for ch, g in zip(chars, glyphs) if g.font in musfonts]
            total.update(ch[0] for ch in chars)
            ours.update(ch[0] for ch in chars if ch[5] in known)
        progs = None
        for ch in chars:
            key = (ch[0], ch[1])
            entry = out.get(key)
            if entry is None:
                entry = out[key] = [0, None] + ([ch[5]] if fnt is not None else [])
            entry[0] += 1
            if entry[1] is None:
                if progs is None:
                    progs = outlines.page_glyphs(doc, page)
                pg = outlines.find(progs, ch[0].split('+')[-1], *ch[2])
                if pg is not None:
                    entry[1] = signature(pg[0].ops(pg[1])) or 'no ink'  # (a blank: not looked up again on each page)
    for entry in out.values():
        if entry[1] == 'no ink':
            entry[1] = None
    if fnt is not None:
        out = {k: v for k, v in out.items() if ours[k[0]] >= 0.8 * total[k[0]]}
    return out


def learn(doc, fnt, family, pages=None, folder=None):
    """Add the signatures of the characters profile `fnt` reads in PDF `doc` (pymupdf document or path) to
    `<family>.shapes.json` in `folder` (default: the user's data folder; none: nothing is learned). Returns the number of
    signatures added."""
    from . import tables
    folder = folder or user_folder()
    if folder is None:
        return 0
    path = pathlib.Path(folder) / f'{family}{SUFFIX}'
    import pymupdf
    doc = pymupdf.open(doc) if isinstance(doc, (str, pathlib.Path)) else doc
    known = tables.known(fnt)
    data = _read(path)
    lib = library()
    added = 0
    for (_, _), (_, sig, c) in font_chars(doc, pages, fnt).items():
        if sig is None or not c.strip() or c not in known:
            continue
        if any(same(sig, s) for s in lib.get(family, {}).get(c, [])) or \
                any(same(sig, s) for s in data.get(c, [])):
            continue
        data.setdefault(c, []).append(sig)
        added += 1
    if added:
        write(path, data)
        library.cache_clear()
    return added


Match = collections.namedtuple('Match', 'family decode matched total')


def _priority(fnt, c):
    """Rank of character `c`'s role in profile `fnt` (table order: noteheads first, symbols after the roles, blank
    last): of two characters drawn alike (SMuFL's dot and repeat dot), the more common reading."""
    from . import tables
    r = tables.role_of(fnt, c)
    order = list(tables.ROLES) + ['symbol', 'blank']
    if r is None:
        return len(order), ''
    return order.index(r[0]), (list(tables.SYMBOLS).index(r[1]) if r[0] == 'symbol' else 0)


def nearest(sig, table, fnt):
    """The character of `table` ({character: [signature, ...]}) drawn like `sig`: the nearest of those it is the
    same glyph as, the most common reading among equally near ones; None if none."""
    hits = []
    for k, sigs in table.items():
        ds = [distance(sig, s) for s in sigs if same(sig, s)]
        if ds:
            box, cells = min(ds, key=lambda d: d[1] + d[0])
            hits.append((round(cells + box, 3), _priority(fnt, k), k))
    return min(hits)[2] if hits else None


def recognise(doc, pages=None):
    """The family whose characters' shapes the PDF's glyphs have, and the decoding they give: Match(family,
    decode={font name: {raw character: family's character}}, matched, total: distinct characters of the font(s)
    decoded and in all), or None. A font is decoded when the family's matches cover at least half its inked
    characters' occurrences and include a notehead; the family is the one whose matches cover most (a family
    extending another, whose shapes it shares, must cover more than it: the parent is tried first)."""
    import pymupdf
    from .. import fonts
    doc = pymupdf.open(doc) if isinstance(doc, (str, pathlib.Path)) else doc
    lib = library()
    chars = font_chars(doc, pages)
    best = None
    from . import tables
    for fam in sorted(lib, key=lambda f: len(tables.ancestors(f))):
        try:
            fnt = fonts.family(fam).font
        except KeyError:
            continue
        # (a family reads the characters of the one it extends too: their shapes count for it, but for the
        # characters it doesn't read, its [unset] ones)
        reads = tables.known(fnt)
        table = collections.defaultdict(list)
        for f in [fam] + tables.ancestors(fam):
            for k, sigs in lib.get(f, {}).items():
                if f == fam or k in reads:
                    table[k] += sigs
        decode, score, n_match, n_total = {}, 0, 0, 0
        by_font = collections.defaultdict(list)
        for (f, c), (n, sig) in chars.items():
            by_font[f].append((c, n, sig))
        for f, items in by_font.items():
            m = {}
            for c, n, sig in items:
                if sig is None:
                    continue
                k = nearest(sig, table, fnt)
                if k is not None:
                    m[c] = k
            total = sum(n for _, n, sig in items if sig is not None)
            got = sum(n for c, n, _ in items if c in m)
            if total and got >= total / 2 and any(k in fnt.NOTEHEADS for k in m.values()):
                decode[f] = m
                score += got
                n_match += len(m)
                n_total += sum(1 for _, _, sig in items if sig is not None)
        if decode and (best is None or score > best[0]):
            best = (score, Match(fam, decode, n_match, n_total))
    return best[1] if best else None


def decode_page(doc, page):
    """One page read by its glyphs' shapes: (family, {(font name without subset prefix, x, y of the origin rounded to
    0.1 pt): the family's character}), or None when no family's shapes match. Each glyph is read by itself, not each
    character code: on a page added from another PDF, several renumbered subsets may share one font name and the same
    codes for different glyphs. Like `recognise`, a font counts when at least half its glyphs are matched."""
    from . import outlines, tables
    from .. import fonts
    m = recognise(doc, [page.number])
    if m is None:
        return None
    fnt = fonts.family(m.family).font
    reads, lib = tables.known(fnt), library()
    table = collections.defaultdict(list)
    for f in [m.family] + tables.ancestors(m.family):
        for k, sigs in lib.get(f, {}).items():
            if f == m.family or k in reads:
                table[k] += sigs
    read, by_font = {}, collections.defaultdict(list)
    for at, (prog, gid) in outlines.page_glyphs(doc, page).items():
        if (id(prog), gid) not in read:
            sig = signature(prog.ops(gid))
            read[id(prog), gid] = (sig is not None, nearest(sig, table, fnt) if sig is not None else None)
        inked, k = read[id(prog), gid]
        if inked:
            by_font[at[0]].append((at, k))
    placed = {}
    for items in by_font.values():
        got = [(at, k) for at, k in items if k is not None]
        if len(got) >= len(items) / 2:
            placed.update(got)
    return (m.family, placed) if any(k in fnt.NOTEHEADS for k in placed.values()) else None


def compose(match, decode=None):
    """A `decode(c, font)` hook reading the match's characters, other characters as `decode` (or as they are)."""
    table = {f: m for f, m in match.decode.items()}

    def dec(c, font):
        m = table.get(font)
        if m is not None and c in m:
            return m[c]
        return decode(c, font) if decode else c
    return dec
