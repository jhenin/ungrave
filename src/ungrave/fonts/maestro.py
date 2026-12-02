"""The Maestro layout: Finale's Maestro (and the fonts sharing Sonata's byte layout). A symbol font:
its characters come as U+F000 + the font's byte, decoded as Mac Roman to the usual Maestro/Sonata
characters ('œ' black notehead, '&' treble clef...); some drivers write the Mac Roman text directly.
Defined by its data file alone: fonts/data/maestro.toml (encoding "symbol")."""
from . import generic

FONT = generic.family_font('maestro')
decode = generic.symbol_decode
# (the tables under their old names, for the backends that import them)
NOTEHEADS, RESTS, ACCID, CLEFS = FONT.NOTEHEADS, FONT.RESTS, FONT.ACCID, FONT.CLEFS
TIME_DIGITS, TIME_SYMBOLS, FLAGS, ARTIC, DYN, DOT = (FONT.TIME_DIGITS, FONT.TIME_SYMBOLS, FONT.FLAGS, FONT.ARTIC,
                                                     FONT.DYN, FONT.DOT)
