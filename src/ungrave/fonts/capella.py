"""Capella's music font: embedded as anonymous TrueType subsets (TT12o00, TT14o00...: one per staff
size), in Capella's own encoding of plain Latin-1 codes ('Â' black notehead, 'A' treble clef, 'K' quarter
rest...). The subset names change from PDF to PDF, so every font holding noteheads is a music font. Dynamics
and fermatas are letters of a text font."""
from fractions import Fraction as F

from .. import vector

NOTEHEADS = {'Â': 'black', '‰': 'half', '„': 'whole'}
RESTS = {'I': F(4), 'J': F(2), 'K': F(1), 'L': F(1, 2)}
ACCID = {'Q': -1, 'R': 0, 'S': 1}
CLEFS = {'A': 'treble', 'E': 'bass'}
CLEF8 = '˛'  # the '8' under an octave clef
TIME_DIGITS = {str(i): i for i in range(10)}
FLAGS = {'Ê': 1, 'Í': 1}  # eighth flag, stem up / down
DOT = '.'
ARTIC = {'.': 'staccato', 'U': 'fermata'}
DYN = {'p': 'p', 'f': 'f', 'm': 'm', 's': 's', 'z': 'z', 'r': 'r'}

FONT = vector.profile(
    NOTEHEADS=NOTEHEADS, RESTS=RESTS, ACCID=ACCID, CLEFS=CLEFS, CLEF8=CLEF8, TIME_DIGITS=TIME_DIGITS,
    FLAGS=FLAGS, DOT=DOT, ARTIC=ARTIC, DYN=DYN, IGNORED=set(' '),
    # dynamics and fermatas are letters of a text font (u = fermata)
    TEXT_SYMBOLS=r'^(?:[pfmszr]+|u)$', TEXT_SYMBOL_MAP={'u': 'U'},
    DOT_IN_BOX=(0.12, 0.035),  # the dot glyph's origin is at its note, the dot at the right of its box
    music_fonts_by_heads=3)
