"""Check a legacy music font's mapping to SMuFL against the fonts themselves: for each byte the mapping gives a SMuFL
glyph, the legacy font's glyph is compared with its SMuFL successor's glyph at that code point (both 4 staff spaces
per em), by their shape signatures (`fonts.shapes.signature`: ink box and a 16x16 grid). The successor redraws the
legacy design, so a mapping entry whose two glyphs differ is suspect. With --family, the ungrave table entries
(keys = the byte read as Mac Roman, the Maestro layout) are listed with the verdict of their byte.

    python scripts/check_legacy.py LEGACY.ttf MAPPING.json SUCCESSOR.otf [--family maestro] [--all]

The fonts come from MakeMusic's font installer (MMFonts.msi, extracted with 7z; kept outside the repo, never
committed); the mappings from openmusx/smufl-mapping (source_json/legacy/<font>.json, MIT, fonts/data/NOTICE.md).
Read-only.
"""
import argparse
import json
import pathlib
import sys

from fontTools.ttLib import TTFont

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))
from ungrave.fonts import shapes, tables  # noqa: E402
from ungrave.fonts.outlines import _Pen  # noqa: E402

# a redrawn glyph of the same design (calibrated on Maestro -> Finale Maestro: heads, clefs, accidentals, dynamic
# letters 0-1% of the cells apart with the same box; articulations redrawn, '>' 5% and flatter, 'S' 10% and wider)
GRID_OK = 0.12   # fraction of the grid's cells (the grid spans the ink box: proportions don't count)
SIZE_OK = 0.30   # its ink box's width and height, relative


class Font:
    def __init__(self, path):
        self.t = TTFont(path)
        self.em = self.t['head'].unitsPerEm
        self.gs = self.t.getGlyphSet()
        self.maps = [s.cmap for s in self.t['cmap'].tables]

    def glyph(self, code):
        for m in self.maps:
            if code in m:
                return m[code]
        return None

    def ops(self, name):
        """The glyph's outline in em units (y up), or None."""
        if name is None or name not in self.gs:
            return None
        pen = _Pen(self.gs)
        self.gs[name].draw(pen)
        k = 1 / self.em
        return [(o[0],) + tuple((p[0] * k, p[1] * k) for p in o[1:]) for o in pen.ops]

    def sig(self, name):
        ops = self.ops(name)
        return shapes.signature(ops) if ops else None


def legacy_glyph(font, byte):
    """The legacy font's glyph for a byte: symbol fonts map U+F000 + byte (Windows), Mac cmaps the byte."""
    return font.glyph(0xF000 + byte) or font.glyph(byte)


def verdict(a, b):
    """'same' / 'moved' (same shape, ink box elsewhere around the origin) / 'different' / 'missing'."""
    if a is None or b is None:
        return 'missing'
    cells = shapes.distance(a, b)[1]
    rel = lambda u, v: abs(u - v) / max(u, v, 0.02)
    size = max(rel(a[2] - a[0], b[2] - b[0]), rel(a[3] - a[1], b[3] - b[1]))
    if cells > GRID_OK or size > SIZE_OK:
        return 'different'
    return 'same' if shapes.same(a, b) else 'moved'


def check(legacy, mapping, successor):
    """{byte: [(smufl name, codepoint, verdict)]}."""
    out = {}
    for name, entries in mapping['glyphs'].items():
        for e in entries:
            cp = int(e['codepoint'][2:], 16)
            for lc in e.get('legacyCodepoints', []):
                # (decimal strings, '33'; or 'U+F021')
                b = int(lc[2:], 16) if str(lc).startswith('U+') else int(lc)
                if b > 0xFF:
                    b -= 0xF000
                if not 0 <= b <= 0xFF:
                    continue
                v = verdict(legacy.sig(legacy_glyph(legacy, b)), successor.sig(successor.glyph(cp)))
                out.setdefault(b, []).append((name, e['codepoint'], v))
    return out


def key_byte(key):
    """An ungrave table key's byte in the Maestro layout (the character read as Mac Roman)."""
    c = tables.char(key) if key.startswith('U+') else key
    if len(c) != 1:
        return None
    if 0xF000 <= ord(c) <= 0xF0FF:
        return ord(c) - 0xF000
    try:
        return c.encode('mac_roman')[0]
    except UnicodeEncodeError:
        return None


def draw(page, ops, x, y, size):
    """Draws an outline (em units, y up) with its origin at (x, y), and a red cross at the origin."""
    from ungrave.fonts.shapes import _contours
    if ops:
        sh = page.new_shape()
        for poly in _contours(ops):
            sh.draw_polyline([(x + px * size, y - py * size) for px, py in poly] + [(x + poly[0][0] * size,
                                                                                     y - poly[0][1] * size)])
        sh.finish(fill=(0, 0, 0), color=None, even_odd=False)
        sh.commit()
    page.draw_line((x - 3, y), (x + 3, y), color=(1, 0, 0), width=0.3)
    page.draw_line((x, y - 3), (x, y + 3), color=(1, 0, 0), width=0.3)


def sheet(path, legacy, successor, rows):
    """A PDF with, per row: the byte, the legacy glyph, the successor's glyph at each mapped code point, names
    (origins marked in red; 28 pt = 7 pt staff spaces)."""
    import pymupdf
    doc = pymupdf.open()
    per = 14
    for i in range(0, len(rows), per):
        page = doc.new_page(width=595, height=842)
        for k, (b, entries) in enumerate(rows[i:i + per]):
            y = 80 + k * 54
            page.draw_line((40, y + 24), (555, y + 24), color=(0.85, 0.85, 0.85))
            page.insert_text((40, y), f'0x{b:02X} {bytes([b]).decode("mac_roman")}', fontsize=9)
            draw(page, legacy.ops(legacy_glyph(legacy, b)), 110, y, 28)
            for j, (name, cp, v) in enumerate(entries[:3]):
                x = 190 + j * 125
                draw(page, successor.ops(successor.glyph(int(cp[2:], 16))), x, y, 28)
                page.insert_text((x + 30, y - 10), name[:24], fontsize=6)
                page.insert_text((x + 30, y - 2), f'{cp} {v}', fontsize=6)
    doc.save(path)


def entries_sheet(path, family, legacy, beside=None):
    """A PDF drawing every entry of an ungrave family (its own and inherited) with the legacy font's glyph for its
    byte, and another font's (`beside`, e.g. Maestro for a family extending it) next to it: an inherited entry
    is right only where the two draw the same symbol."""
    import pymupdf
    rows = []
    for sec, vals in tables.raw(family).items():
        if sec in tables.ROLES or sec == 'symbol':
            rows += [(sec, key, val, key_byte(key)) for key, val in vals.items()
                     if key_byte(key) not in (None, 0x20)]
    doc = pymupdf.open()
    per = 36
    for i in range(0, len(rows), per):
        page = doc.new_page(width=595, height=842)
        for k, (sec, key, val, b) in enumerate(rows[i:i + per]):
            x0, y = 30 + (k // 18) * 290, 60 + (k % 18) * 43
            page.insert_text((x0, y), f'0x{b:02X} [{sec[:6]}] = {val}'[:34], fontsize=7)
            draw(page, legacy.ops(legacy_glyph(legacy, b)), x0 + 150, y, 24)
            if beside:
                draw(page, beside.ops(legacy_glyph(beside, b)), x0 + 215, y, 24)
    doc.save(path)
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('legacy')
    ap.add_argument('mapping')
    ap.add_argument('successor')
    ap.add_argument('--family', help="an ungrave family whose entries to list with their bytes' verdicts")
    ap.add_argument('--all', action='store_true', help='list every mapped byte, not only the doubtful ones')
    ap.add_argument('--sheet', help='a PDF drawing each listed byte: legacy glyph, then the successor glyph(s)')
    ap.add_argument('--entries-sheet', help="with --family: a PDF drawing each of the family's entries in the legacy "
                                            "font (and --beside's)")
    ap.add_argument('--beside', help="another legacy font for --entries-sheet (the parent family's)")
    a = ap.parse_args()
    legacy, successor = Font(a.legacy), Font(a.successor)
    res = check(legacy, json.load(open(a.mapping, encoding='utf-8')), successor)
    count = {}
    listed = []
    for b in sorted(res):
        vs = {v for _, _, v in res[b]}
        best = 'same' if 'same' in vs else 'moved' if 'moved' in vs else 'missing' if vs == {'missing'} else 'different'
        count[best] = count.get(best, 0) + 1
        if a.all or best in ('different', 'missing'):
            listed.append((b, res[b]))
            print(f'0x{b:02X} {bytes([b]).decode("mac_roman")!r}: {best}: '
                  + ', '.join(f'{n} {cp} {v}' for n, cp, v in res[b]))
    print('bytes:', ', '.join(f'{n} {k}' for k, n in sorted(count.items())))
    if a.sheet:
        sheet(a.sheet, legacy, successor, [r for r in listed if any(v != 'missing' for _, _, v in r[1])])
    if a.family and a.entries_sheet:
        n = entries_sheet(a.entries_sheet, a.family, legacy, Font(a.beside) if a.beside else None)
        print(f'{a.entries_sheet}: {n} entries')
    if a.family:
        print(f'== {a.family}: its own entries by verdict of their byte')
        for sec, vals in tables.raw(a.family).items():
            if sec not in tables.ROLES and sec != 'symbol':
                continue
            for key, val in vals.items():
                b = key_byte(key)
                vs = sorted({v for _, _, v in res.get(b, [])}) if b is not None else []
                best = ('same' if 'same' in vs else 'moved' if 'moved' in vs else
                        (vs[0] if vs else 'unmapped'))
                if a.all or best not in ('same', 'moved'):
                    names = ', '.join(n for n, _, _ in res.get(b, []))
                    print(f'  [{sec}] {key!r} = {val!r}: {best} {names}')


if __name__ == '__main__':
    main()
