"""SMuFL fonts (Leland, Bravura...): glyphs at their standard codepoints; metronome notes in the
companion text font (e.g. LelandText)."""
from fractions import Fraction as F

from .. import vector

# ---------- SMuFL glyph tables ----------
NOTEHEADS = {'': 'breve', '': 'breve', '': 'whole', '': 'half', '': 'black'}
RESTS = {'': F(8), '': F(4), '': F(2), '': F(1), '': F(1, 2),
         '': F(1, 4), '': F(1, 8), '': F(1, 16)}
ACCID = {'': -1, '': 0, '': 1, '': 2, '': -2}
ACC_PAREN = ''  # parentheses around cautionary accidentals
# clef glyph -> (clef name, line of its reference: 1 = bottom line)
CLEFS = {'': 'treble', '': 'treble8', '': 'treble8va', '': 'bass',
         '': 'bass8', '': 'c'}
TIME_DIGITS = {chr(0xe080 + i): i for i in range(10)}
TIME_SYMBOLS = {'': (4, 4, 'common'), '': (2, 2, 'cut')}
FLAGS = {'': 1, '': 1, '': 2, '': 2, '': 3, '': 3,
         '': 4, '': 4}
DOT = ''
TUPLET_DIGITS = {chr(0xe880 + i): i for i in range(10)}
ARTIC = {'': 'accent', '': 'accent', '': 'staccato', '': 'staccato',
         '': 'tenuto', '': 'tenuto', '': 'staccatissimo', '': 'staccatissimo',
         '': 'marcato', '': 'marcato', '': 'fermata', '': 'fermata-below',
         '': 'breath', '': 'breath'}
DYN = {'': 'p', '': 'm', '': 'f', '': 'r', '': 's', '': 'z',
       '': 'n', '': 'pppppp', '': 'ppppp', '': 'pppp', '': 'ppp',
       '': 'pp', '': 'mp', '': 'mf', '': 'pf', '': 'ff', '': 'fff',
       '': 'ffff', '': 'fffff', '': 'ffffff', '': 'fp', '': 'fz',
       '': 'sf', '': 'sfp', '': 'sfpp', '': 'sfz', '': 'sfzp',
       '': 'sffz', '': 'rf', '': 'rfz'}
# glyphs that are understood without producing anything
IGNORED = set('') | set(ACC_PAREN)
# metronome-mark note glyphs (text font, e.g. LelandText): -> (type, has_dot)
MET_NOTES = {'': 'breve', '': 'whole', '': 'half', '': 'half',
             '': 'quarter', '': 'quarter', '': 'eighth', '': 'eighth',
             '': '16th', '': '16th'}
MET_DOT = ''


FONT = vector.profile(
    NOTEHEADS=NOTEHEADS, RESTS=RESTS, ACCID=ACCID, ACC_PAREN=ACC_PAREN, CLEFS=CLEFS,
    TIME_DIGITS=TIME_DIGITS, TIME_SYMBOLS=TIME_SYMBOLS, FLAGS=FLAGS, DOT=DOT, TUPLET_DIGITS=TUPLET_DIGITS,
    ARTIC=ARTIC, DYN=DYN, IGNORED=IGNORED, MET_NOTES=MET_NOTES, MET_DOT=MET_DOT,
    BRACE_GLYPHS='\ue000',  # brace
    BRACKET_ENDS='\ue003\ue004')  # bracket top and bottom
