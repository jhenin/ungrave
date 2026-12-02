"""SMuFL fonts (Leland, Bravura...): glyphs at their standard codepoints; metronome notes in the
companion text font (e.g. LelandText)."""
from .. import vector
from . import tables

# the glyph tables: fonts/data/smufl.toml (module names kept for the backends that import them)
_T = tables.load('smufl')
NOTEHEADS, RESTS, ACCID, CLEFS = _T['NOTEHEADS'], _T['RESTS'], _T['ACCID'], _T['CLEFS']
TIME_DIGITS, TIME_SYMBOLS, FLAGS, TUPLET_DIGITS = _T['TIME_DIGITS'], _T['TIME_SYMBOLS'], _T['FLAGS'], _T['TUPLET_DIGITS']
ARTIC, DYN, MET_NOTES, IGNORED = _T['ARTIC'], _T['DYN'], _T['MET_NOTES'], _T['IGNORED']
DOT, MET_DOT, ACC_PAREN = _T['DOT'], _T['MET_DOT'], _T['ACC_PAREN']


FONT = vector.profile(**_T)
