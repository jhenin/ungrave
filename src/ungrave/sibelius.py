"""Sibelius backend: PDFs from Sibelius (seen: Sibelius 7.5 through a PostScript driver and Distiller),
music fonts Opus and OpusSpecial, dynamics in OpusText.

Same drawing conventions as MuseScore (stroked staff lines, thin stems, thicker barlines, filled beams
and slurs), so it runs the `vector` pipeline with a profile. Opus is a symbol font with the same
character layout as Finale's Maestro (U+F000 + byte, decoded as Mac Roman: 'œ' black notehead...);
OpusSpecial holds a few more symbols (rest dots, the treble-8 clef, braces, bracket ends), mapped
here onto the Maestro characters.
"""
from fractions import Fraction as F

from . import finale, vector

TUPLET_GLYPHS = [chr(0xE880 + i) for i in range(10)]  # (SMuFL's tuplet digits, as internal symbols)
MUSIC_FONTS = ('Opus', 'OpusStd')           # Sibelius 7 / Sibelius 2022
SPECIAL_FONTS = ('OpusSpecial', 'OpusSpecialStd')
TEXT_FONTS = ('OpusText', 'OpusTextStd')
# OpusSpecial byte -> Maestro character, or a token of the profile (None: drawn, nothing to read)
SPECIAL = {0xAA: '.', 0xDC: '⁸', 0x7B: '{', 0xA1: None, 0xA2: None, 0xF2: '▬',  # ▬: breve rest
           0x20: None, 0x3C: None, 0x3E: None}  # space, parentheses of a cautionary accidental


def font_name(font):
    """The font's name without a subset prefix ('ABCDEF+OpusStd' -> 'OpusStd')."""
    return (font or '').split('+')[-1]


def byte_of(c):
    """The font byte of a character: U+F000 + byte (older PDFs) or its Mac Roman text (Sibelius 2022:
    'œ' is U+0153), else None."""
    o = ord(c)
    if 0xF000 <= o <= 0xF0FF:
        return o - 0xF000
    try:
        return c.encode('mac_roman')[0]
    except UnicodeEncodeError:
        return None


def decode(c, font=None):
    b = byte_of(c)
    if b is None:
        return c
    if font_name(font) in SPECIAL_FONTS:
        m = SPECIAL.get(b, '§' + bytes([b]).decode('mac_roman'))
        return m if m is not None else ' '
    return bytes([b]).decode('mac_roman')


OPUS = vector.profile(
    finale.MAESTRO, decode=decode,
    extra_fonts=SPECIAL_FONTS, BRACE_GLYPHS='{', BRACE_HEIGHT=1.0, CLEF8='⁸',
    ACCID=dict(finale.ACCID, **{'∫': -2, '‹': 2}),  # Opus's double flat and double sharp
    NOTEHEADS=dict(finale.NOTEHEADS, **{'›': 'breve'}), RESTS=dict(finale.RESTS, **{'▬': F(8)}),  # breves
    verticals=None,  # barlines are thicker than stems
    LYRIC_DASH_HYPHEN=True,  # "be-" then "lieve": the hyphen typed at the end of the syllable (Sibelius 2022)
    # the text font OpusText holds dynamics letters and tuplet numbers (mapped to tuplet digit glyphs)
    TEXT_SYMBOLS=r'^(?:[pfmszr]+|[0-9]+)$', TEXT_SYMBOL_FONTS=TEXT_FONTS,
    TEXT_SYMBOL_MAP={str(i): TUPLET_GLYPHS[i] for i in range(10)},
    ITALIC_DYNAMICS=True,  # dynamics may be typed in the italic text font ("f" in Times, Sibelius 2022)
    # metronome mark notes are letters of OpusText: "(q=100)"
    MET_NOTES={'w': 'whole', 'h': 'half', 'q': 'quarter', 'e': 'eighth', 'x': '16th'}, MET_FONTS=TEXT_FONTS,
    TUPLET_DIGITS={TUPLET_GLYPHS[i]: i for i in range(10)},
    text_filter=lambda s: font_name(s['font']) not in TEXT_FONTS or s['text'].strip() not in ('', ' '))
PROFILE = OPUS


def detect(doc):
    """True for a PDF whose music font is Sibelius's Opus (or OpusStd)."""
    for page in list(doc)[:2]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if font_name(s["font"]) in MUSIC_FONTS and any(decode(c["c"]) == 'œ' for c in s["chars"]):
                        return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=OPUS)
