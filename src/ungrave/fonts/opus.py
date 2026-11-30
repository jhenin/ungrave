"""Sibelius's Opus fonts: Opus has Maestro's byte layout (U+F000 + byte, or Mac Roman text in Sibelius
2022's OpusStd); OpusSpecial holds a few more symbols (rest dots, the octave '8' of a clef, braces, bracket
ends), mapped onto the Maestro characters; OpusText holds dynamics letters, tuplet numbers and metronome
notes."""
from fractions import Fraction as F

from .. import vector
from . import maestro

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

FONT = vector.profile(
    maestro.FONT, decode=decode,
    extra_fonts=SPECIAL_FONTS, BRACE_GLYPHS='{', BRACE_HEIGHT=1.0, CLEF8='⁸',
    ACCID=dict(maestro.ACCID, **{'∫': -2, '‹': 2}),  # Opus's double flat and double sharp
    NOTEHEADS=dict(maestro.NOTEHEADS, **{'›': 'breve'}), RESTS=dict(maestro.RESTS, **{'▬': F(8)}),  # breves
    # the text font OpusText holds dynamics letters and tuplet numbers (mapped to tuplet digit glyphs)
    TEXT_SYMBOLS=r'^(?:[pfmszr]+|[0-9]+)$', TEXT_SYMBOL_FONTS=TEXT_FONTS,
    TEXT_SYMBOL_MAP={str(i): TUPLET_GLYPHS[i] for i in range(10)},
    # metronome mark notes are letters of OpusText: "(q=100)"
    MET_NOTES={'w': 'whole', 'h': 'half', 'q': 'quarter', 'e': 'eighth', 'x': '16th'}, MET_FONTS=TEXT_FONTS,
    TUPLET_DIGITS={TUPLET_GLYPHS[i]: i for i in range(10)},
    text_filter=lambda s: font_name(s['font']) not in TEXT_FONTS or s['text'].strip() not in ('', ' '))
