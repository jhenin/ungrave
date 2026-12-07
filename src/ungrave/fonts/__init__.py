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

`smufl`, `maestro` and `capella` are defined by their data files alone (a [font] section: `generic`); so is any
other `data/*.toml` with a [font] section: a new font needs no module. `opus` and `emmentaler` have code of their
own. `families()` lists them all, for `identify` and `ungrave-glyphs`.
"""
import collections
import re
from typing import Callable, NamedTuple

from . import capella, emmentaler, generic, maestro, opus, smufl, tables

# the families with a module of their own, and the program whose habits their PDFs are read with
CODE_PROGRAMS = {'opus': 'sibelius', 'emmentaler': 'lilypond'}


class Family(NamedTuple):
    name: str
    font: object            # the FONT profile
    names: tuple            # font names that are this family (subset prefix left out); (): recognised by content
    by_name: bool           # the name alone says it (glyph names: the content can't be read without the PDF)
    font_for: Callable      # doc -> the profile for this PDF


def families():
    """Every font family: those with a module, then those defined by a data file ([font])."""
    out = [Family('opus', opus.FONT, opus.MUSIC_FONTS + opus.SPECIAL_FONTS, False, lambda doc: opus.FONT),
           Family('emmentaler', emmentaler.FONT, emmentaler.FONTS, True, emmentaler.font_for)]
    for fam in tables.data_families():
        f = generic.settings(fam)
        out.append(Family(fam, generic.family_font(fam), tuple(f.get('names', ())),
                          f.get('encoding') == 'glyph-names', lambda doc, fam=fam: generic.font_for(fam, doc)))
    return out


def family(name):
    """The family called `name` (KeyError if none)."""
    for f in families():
        if f.name == name:
            return f
    raise KeyError(name)


def font_for(name, doc):
    """Family `name`'s profile for this PDF."""
    return family(name).font_for(doc)


def _name(font):
    return (font or '').split('+')[-1]


def _known(fnt):
    """Every character a family's tables read (a font made mostly of them is that family's)."""
    return tables.known(fnt, ('notehead', 'rest', 'accidental', 'clef', 'time_digit', 'time_symbol', 'flag', 'dot',
                              'articulation', 'dynamic', 'tuplet_digit', 'line', 'repeat_dots', 'tremolo'))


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
    fams = families()
    for font, cnt in chars.items():
        total = sum(cnt.values())
        name = _name(font)
        named = [f for f in fams if f.by_name and name in f.names]
        if named:
            found[named[0].name].append((font, total, 1.0))
            continue
        for f in fams:
            if f.by_name or (f.names and name not in f.names):
                continue
            fam, fnt, dec = f.name, f.font, f.font.decode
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
    the family with the most noteheads in such fonts wins (a font holding under a tenth of the most noteheads a font of
    the PDF holds doesn't count). A family recognised by its font names beats those
    recognised by content alone, and a family beats the one it `extends` (Opus has Maestro's layout: the Opus
    reading includes it); a family recognised by content beats its parent only where it reads more of the fonts
    (Sonata's staff-line glyphs: a Maestro PDF, which both read alike, is Maestro's)."""
    best, shares, main = {}, {}, {}
    ev = evidence(doc)
    # (a font with a few "noteheads" beside one with hundreds is a text font: its letters 'w', 'o'... don't decide)
    most = max((h for fonts in ev.values() for _, h, _ in fonts), default=0)
    for fam, fonts in ev.items():
        fonts = [f for f in fonts if f[1] >= 0.1 * most]
        heads = sum(h for _, h, share in fonts if share >= 0.8)
        if heads >= 3:
            best[fam] = heads
            shares[fam] = {font: share for font, _, share in fonts}
            # (its music font: the one with the most noteheads; a text font with a stray 'w' doesn't decide)
            main[fam] = max((f for f in fonts if f[2] >= 0.8), key=lambda f: f[1])[0]
    by_name = {f.name for f in families() if f.names}
    named = by_name & set(best)
    if named:
        best = {f: h for f, h in best.items() if f in named}
    for fam in list(best):
        for a in tables.ancestors(fam):
            if a in best and fam not in by_name and not \
                    shares[fam][main[fam]] > shares[a].get(main[fam], 0) + 0.01:
                best.pop(fam, None)
                break
            best.pop(a, None)
    return max(best, key=best.get) if best else None
