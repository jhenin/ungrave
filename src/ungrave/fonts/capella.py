"""Capella's music font: embedded as anonymous TrueType subsets (TT12o00, TT14o00...: one per staff
size), in Capella's own encoding of plain Latin-1 codes ('Â' black notehead, 'A' treble clef, 'K' quarter
rest...). The subset names change from PDF to PDF, so every font holding noteheads is a music font. Dynamics
and fermatas are letters of a text font. Defined by its data file alone: fonts/data/capella.toml."""
from . import generic

FONT = generic.family_font('capella')
# (the tables under their old names, for the backends that import them)
NOTEHEADS, RESTS, ACCID, CLEFS, CLEF8 = FONT.NOTEHEADS, FONT.RESTS, FONT.ACCID, FONT.CLEFS, FONT.CLEF8
TIME_DIGITS, FLAGS, DOT, ARTIC, DYN = FONT.TIME_DIGITS, FONT.FLAGS, FONT.DOT, FONT.ARTIC, FONT.DYN
