"""Sibelius's Opus fonts (and Helsinki, laid out like them): Opus has Maestro's byte layout (U+F000 + byte, or Mac Roman text in Sibelius
2022's OpusStd); OpusSpecial holds a few more symbols (rest dots, the octave '8' of a clef, braces, bracket
ends), mapped onto the Maestro characters; OpusText holds dynamics letters, tuplet numbers and metronome
notes."""
from .. import vector
from . import tables

TUPLET_GLYPHS = [chr(0xE880 + i) for i in range(10)]  # (SMuFL's tuplet digits, as internal symbols)
# Sibelius 7 / Sibelius 2022 and later; Helsinki, Sibelius's other music font, has Opus's layout; so does Orso (a
# publisher's fonts, one for each of Opus's three)
MUSIC_FONTS = ('Opus', 'OpusStd', 'Helsinki', 'HelsinkiStd', 'OrsoStd')
SPECIAL_FONTS = ('OpusSpecial', 'OpusSpecialStd', 'HelsinkiSpecial', 'HelsinkiSpecialStd', 'OrsoSpecial')
TEXT_FONTS = ('OpusText', 'OpusTextStd', 'HelsinkiText', 'HelsinkiTextStd', 'OrsoText')
# OpusSpecial byte -> Maestro character, or a token of the profile (None: drawn, nothing to read):
# fonts/data/opus.toml, [special]
SPECIAL = {int(b, 16): c or None for b, c in tables.section('opus', 'special').items()}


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


# the glyph tables: fonts/data/opus.toml (Maestro's, extended); OpusText's tuplet digits are mapped onto its
# [tuplet_digit] characters (SMuFL's tuplet digits, as internal symbols), its metronome notes are [metronome_note]
FONT = vector.profile(
    **tables.load('opus'), decode=decode,
    extra_fonts=SPECIAL_FONTS, BRACE_HEIGHT=1.0,
    TEXT_SYMBOLS=r'^(?:[pfmszr]+|[0-9]+)$', TEXT_SYMBOL_FONTS=TEXT_FONTS,
    # (OpusText's letter m: SMuFL's dynamic m, opus.toml; byte 0x6D of the music font is the short trill)
    TEXT_SYMBOL_MAP={str(i): TUPLET_GLYPHS[i] for i in range(10)} | {'m': '\ue521'},
    MET_FONTS=TEXT_FONTS,
    text_filter=lambda s: font_name(s['font']) not in TEXT_FONTS or s['text'].strip() not in ('', ' '))
