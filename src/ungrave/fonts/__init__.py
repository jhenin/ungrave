"""Music font families: what a PDF's music font tells about reading it.

Each module describes one family: its glyph tables (font characters -> the symbols `vector` reads), how the
PDF encodes its characters (`decode`), its metrics and its companion fonts, as a `vector` profile `FONT`
holding only what follows from the font. A program's habits (how it draws, places, spells things) are added
on top by the backends. The glyph tables themselves are data: `data/<family>.toml`, read by `tables`
(see there for the sections; `ungrave-glyphs` lists what a PDF's fonts hold that the tables don't).

- `maestro`: the Maestro layout (Finale's Maestro; Sonata's byte layout): U+F000 + byte or Mac Roman text.
- `opus`: Sibelius's Opus fonts (Maestro's layout, plus OpusSpecial and the OpusText symbols).
- `smufl`: SMuFL fonts (Leland, Bravura...): standard codepoints.
- `emmentaler`: LilyPond's Emmentaler, re-encoded by Ghostscript: read through its glyph names, as SMuFL.
- `capella`: Capella's own font, in anonymous TrueType subsets.
"""
import collections
import re

from . import capella, emmentaler, maestro, opus, smufl, tables


def _name(font):
    return (font or '').split('+')[-1]


def _known(fnt):
    """Every character a family's tables read (a font made mostly of them is that family's)."""
    return tables.known(fnt, ('notehead', 'rest', 'accidental', 'clef', 'time_digit', 'time_symbol', 'flag', 'dot',
                              'articulation', 'dynamic', 'tuplet_digit'))


def font_chars(doc, pages=3):
    """{font name: Counter of its characters} over the first pages (spaces left out)."""
    out = collections.defaultdict(collections.Counter)
    for page in list(doc)[:pages]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for c in s["chars"]:
                        if c["c"].strip():
                            out[s["font"]][c["c"]] += 1
    return out


def evidence(doc):
    """{family: [(font, noteheads, share of its characters the family reads)]}: what each family finds in
    the PDF's fonts. Only content is used: font names where a family has its own (Opus, Emmentaler)."""
    chars = font_chars(doc)
    found = collections.defaultdict(list)
    for font, cnt in chars.items():
        total = sum(cnt.values())
        name = _name(font)
        if name in emmentaler.FONTS:
            found['emmentaler'].append((font, total, 1.0))
            continue
        for fam, fnt, dec in (('opus', opus.FONT, opus.decode), ('maestro', maestro.FONT, maestro.decode),
                              ('smufl', smufl.FONT, None), ('capella', capella.FONT, None)):
            if fam == 'opus' and name not in opus.MUSIC_FONTS:
                continue
            known = _known(fnt)
            read = collections.Counter()
            for c, n in cnt.items():
                read[dec(c, font) if dec else c] += n
            heads = sum(n for c, n in read.items() if c in fnt.NOTEHEADS)
            share = sum(n for c, n in read.items() if c in known) / total
            if heads:
                found[fam].append((font, heads, round(share, 2)))
    return found


def identify(doc):
    """The music font family of the PDF, from its fonts' content, or None. A family needs a font with
    noteheads made mostly (80%) of its symbols (a text font holding a few 'w' or 'Â' is mostly other letters);
    the family with the most noteheads in such fonts wins."""
    best = {}
    for fam, fonts in evidence(doc).items():
        heads = sum(h for _, h, share in fonts if share >= 0.8)
        if heads >= 3:
            best[fam] = heads
    if 'opus' in best:
        best.pop('maestro', None)  # (Opus has Maestro's layout: the Opus reading includes it)
    return max(best, key=best.get) if best else None
