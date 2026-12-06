"""LilyPond's Emmentaler: PDFs engraved by LilyPond (seen: 2.18 through Ghostscript), music font Emmentaler.

Ghostscript renumbers the characters of the embedded Emmentaler subsets in order of use (code 0, 1,
2...), but the font's /Encoding names each code in its /Differences array with Emmentaler's glyph
names ('noteheads.s2', 'clefs.G', 'rests.1'...). The names are read from the PDF and mapped to SMuFL
characters, so the MuseScore (SMuFL) tables are used. A name without a mapping is kept as '<name>' and
reported as an unknown glyph.
"""
import re

import pymupdf

from .. import vector
from . import names, smufl, tables

# Emmentaler glyph name -> SMuFL character (read with the SMuFL tables): fonts/data/emmentaler.toml, [names]
NAMES = {n: tables.char(c) for n, c in tables.section('emmentaler', 'names').items()}
# glyphs of ancient notation (mensural, Gregorian...): in a modern edition, only the editor's display of the
# original (incipit, proportion signs above the staff)
ANCIENT = re.compile(r'mensural|petrucci|vaticana|medicaea|hufnagel|kievan|blackpetrucci')
# LilyPond's sizes of Emmentaler (staff heights in points): the small ones hold cue notes and editorial
# accidentals
FONTS = tuple(f'Emmentaler-{n}' for n in (11, 13, 14, 16, 18, 20, 23, 26))
# LilyPond 2.12's dynamics: letters of a font of their own (later versions draw them in Emmentaler), read as SMuFL's
ALPHABET = tuple(f'feta-alphabet{n}' for n in (11, 13, 14, 16, 18, 20, 23, 26))
DYNAMIC_LETTERS = {'p': '\ue520', 'm': '\ue521', 'f': '\ue522', 'r': '\ue523', 's': '\ue524', 'z': '\ue525',
                   'n': '\ue526'}


def font_name(name):
    return name.split('+')[-1]


def differences(doc):
    """{font name: {code: glyph name}} from the /Differences of the Emmentaler fonts' encodings."""
    out = {}
    for page in doc:
        for xref, _, _, name, _, _ in page.get_fonts():
            name = font_name(name)
            if name in FONTS and name not in out:
                out[name] = names.differences(doc, xref)
    return out


def make_decode(doc):
    """The `decode` hook for this PDF: Emmentaler characters -> SMuFL characters by glyph name. A code
    not in /Differences keeps its standard name (WinAnsi: '3' is 'three')."""
    diffs = differences(doc)
    std = {str(i): n for i, n in enumerate(('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven',
                                            'eight', 'nine'))}

    def decode(c, font=None):
        name = font_name(font or '')
        if name in ALPHABET:
            return DYNAMIC_LETTERS.get(c, c)
        if name not in FONTS:
            return c
        g = diffs.get(name, {}).get(ord(c)) or std.get(c, c)
        if not g.strip():
            return g
        if g in NAMES:
            return NAMES[g]  # (the neomensural notes a modern edition uses, a final longa, are read)
        if ANCIENT.search(g):
            return ''  # original notation shown by the editor (incipit, signs above the staff): not read
        return f'<{g}>'
    return decode


# LilyPond's italic text fonts (2.18: Century Schoolbook L; 2.20-2.22: TeX Gyre Schola; 2.24: C059): the '8'
# of an octave clef is a small italic digit set in one of them
ITALIC_FONTS = ('CenturySchL-Ital', 'TeXGyreSchola-Italic', 'C059-Italic')
CLEF8 = ''  # SMuFL clef8


def stacked_digits(s):
    """A span of digits set one above the other (a proportion '3/2' shown over the staff with the original
    mensuration sign): not a text."""
    cs = [(x, xe) for c, x, xe in s['chars'] if c.strip()]
    return not (s['text'].strip().isdigit() and len(cs) > 1 and all(abs(x - cs[0][0]) < 0.5 for x, _ in cs))


FONT = vector.profile(
    smufl.FONT, extra_fonts=FONTS + ALPHABET,
    TIME_DIGIT_DY=1,  # a time-signature digit's origin is its baseline
    CLEF8=CLEF8, TEXT_SYMBOLS=r'^8$', TEXT_SYMBOL_FONTS=ITALIC_FONTS, TEXT_SYMBOL_MAP={'8': CLEF8},
    text_filter=stacked_digits,
    IGNORED=smufl.FONT.IGNORED | {'', ' '})


def font_for(doc):
    """The profile for this PDF: the glyph names of its own Emmentaler subsets decode its characters."""
    return vector.profile(FONT, decode=make_decode(doc))
