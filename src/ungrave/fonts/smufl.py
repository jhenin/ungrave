"""SMuFL fonts (Leland, Bravura...): glyphs at their standard codepoints; metronome notes in the
companion text font (e.g. LelandText). Defined by its data file alone: fonts/data/smufl.toml."""
from . import generic

FONT = generic.family_font('smufl')
# (the tables under their old names, for the backends that import them)
NOTEHEADS, RESTS, ACCID, CLEFS = FONT.NOTEHEADS, FONT.RESTS, FONT.ACCID, FONT.CLEFS
TIME_DIGITS, TIME_SYMBOLS, FLAGS, TUPLET_DIGITS = FONT.TIME_DIGITS, FONT.TIME_SYMBOLS, FONT.FLAGS, FONT.TUPLET_DIGITS
ARTIC, DYN, MET_NOTES, IGNORED = FONT.ARTIC, FONT.DYN, FONT.MET_NOTES, FONT.IGNORED
DOT, MET_DOT, ACC_PAREN = FONT.DOT, FONT.MET_DOT, FONT.ACC_PAREN
