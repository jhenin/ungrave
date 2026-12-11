"""LilyPond backend: PDFs engraved by LilyPond (seen: 2.18 through Ghostscript), music font Emmentaler.

Ghostscript renumbers the characters of the embedded Emmentaler subsets in order of use (code 0, 1,
2...), but the font's /Encoding names each code in its /Differences array with Emmentaler's glyph
names ('noteheads.s2', 'clefs.G', 'rests.1'...). The names are read from the PDF and mapped to SMuFL
characters, so the MuseScore (SMuFL) tables are used. A name without a mapping is kept as '<name>' and
reported as an unknown glyph.
"""
import pymupdf

from . import vector
from .fonts import emmentaler
from .fonts.emmentaler import (ANCIENT, CLEF8, FONTS, ITALIC_FONTS, NAMES, differences,  # noqa: F401
                               font_name, make_decode, stacked_digits)

# LilyPond's own habits: a minimum space between lyric words (0.173 em), a word's syllables set closer when
# there is no room for a hyphen (it leaves the hyphen out)
LILYPOND = vector.profile(emmentaler.FONT, LYRIC_WORD_SPACE=0.16)
PROFILE = LILYPOND


def detect(doc):
    """True for a PDF made by LilyPond (creator metadata)."""
    return 'lilypond' in ((doc.metadata or {}).get('creator') or '').lower()


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    fnt = vector.profile(LILYPOND, decode=make_decode(pymupdf.open(src)))
    return vector.convert(src, dst, first_page, last_page, fnt=fnt)
