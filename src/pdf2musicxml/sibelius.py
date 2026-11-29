"""Sibelius backend: PDFs from Sibelius (seen: Sibelius 7.5 through a PostScript driver and Distiller),
music fonts Opus and OpusSpecial, dynamics in OpusText.

Same drawing conventions as MuseScore (stroked staff lines, thin stems, thicker barlines, filled beams
and slurs), so it runs the `vector` pipeline with a profile. Opus is a symbol font with the same
character layout as Finale's Maestro (U+F000 + byte, decoded as Mac Roman: 'œ' black notehead...);
OpusSpecial holds a few more symbols (rest dots, the treble-8 clef, braces, bracket ends), mapped
here onto the Maestro characters.
"""
from . import finale, vector

# OpusSpecial byte -> Maestro character, or a token of the profile (None: drawn, nothing to read)
SPECIAL = {0xAA: '.', 0xDC: '⁸', 0x7B: '{', 0xA1: None, 0xA2: None}


def decode(c, font=None):
    o = ord(c)
    if not 0xF000 <= o <= 0xF0FF:
        return c
    if font == 'OpusSpecial':
        m = SPECIAL.get(o - 0xF000, '§' + bytes([o - 0xF000]).decode('mac_roman'))
        return m if m is not None else ' '
    return bytes([o - 0xF000]).decode('mac_roman')


OPUS = vector.profile(
    finale.MAESTRO, decode=decode, extra_fonts=('OpusSpecial',), BRACE_GLYPHS='{', BRACE_HEIGHT=1.0, CLEF8='⁸',
    verticals=None,  # barlines are thicker than stems
    TEXT_SYMBOLS=r'^[pfmszr]+$',  # dynamics: letters of the text font OpusText
    text_filter=lambda s: s['font'] != 'OpusText' or s['text'].strip() not in ('', ' '))
PROFILE = OPUS


def detect(doc):
    """True for a PDF whose music font is Sibelius's Opus."""
    for page in list(doc)[:2]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if s["font"].split('+')[-1] == 'Opus' and any(decode(c["c"]) == 'œ' for c in s["chars"]):
                        return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=OPUS)
