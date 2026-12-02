"""The Maestro layout: Finale's Maestro (and the fonts sharing Sonata's byte layout). A symbol font:
its characters come as U+F000 + the font's byte, decoded as Mac Roman to the usual Maestro/Sonata
characters ('œ' black notehead, '&' treble clef...); some drivers write the Mac Roman text directly."""
from .. import vector
from . import tables

# the glyph tables: fonts/data/maestro.toml (module names kept for the backends that import them)
_T = tables.load('maestro')
NOTEHEADS, RESTS, ACCID, CLEFS = _T['NOTEHEADS'], _T['RESTS'], _T['ACCID'], _T['CLEFS']
TIME_DIGITS, TIME_SYMBOLS, FLAGS, ARTIC, DYN, DOT = (_T['TIME_DIGITS'], _T['TIME_SYMBOLS'], _T['FLAGS'], _T['ARTIC'],
                                                     _T['DYN'], _T['DOT'])


def decode(c, font=None):
    o = ord(c)
    return bytes([o - 0xF000]).decode('mac_roman') if 0xF000 <= o <= 0xF0FF else c


FONT = vector.profile(
    **_T, decode=decode,
    # symbols of other fonts (e.g. the system separator) are not text
    text_filter=lambda s: not all(0xF000 <= ord(c) <= 0xF0FF for c in s["text"].strip()))
