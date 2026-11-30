"""The Maestro layout: Finale's Maestro (and the fonts sharing Sonata's byte layout). A symbol font:
its characters come as U+F000 + the font's byte, decoded as Mac Roman to the usual Maestro/Sonata
characters ('œ' black notehead, '&' treble clef...); some drivers write the Mac Roman text directly."""
from fractions import Fraction as F

from .. import vector

NOTEHEADS = {'œ': 'black', '˙': 'half', 'w': 'whole', 'W': 'breve'}
RESTS = {'∑': F(4), 'Ó': F(2), 'Œ': F(1), '‰': F(1, 2), '≈': F(1, 4), '®': F(1, 8), 'Ù': F(1, 16)}
ACCID = {'b': -1, 'n': 0, '#': 1, 'Ü': 2, 'º': -2}
CLEFS = {'&': 'treble', 'V': 'treble8', '?': 'bass', 'B': 'c'}
TIME_DIGITS = {str(i): i for i in range(10)}
TIME_SYMBOLS = {'c': (4, 4, 'common'), 'C': (2, 2, 'cut')}
FLAGS = {'j': 1, 'J': 1, 'r': 2, 'R': 2, 'Â': 3, 'Ù': 3}
ARTIC = {'>': 'accent', '.': 'staccato', '-': 'tenuto', '^': 'marcato', 'U': 'fermata', 'u': 'fermata-below',
         ',': 'breath'}
DYN = {'p': 'p', 'f': 'f', 'π': 'pp', 'ƒ': 'ff', 'P': 'mp', 'F': 'mf', 'S': 'sf', 'Z': 'fz', 'm': 'm',  # ('r' is a sixteenth flag)
       'z': 'z', 's': 's'}
DOT = '.'


def decode(c, font=None):
    o = ord(c)
    return bytes([o - 0xF000]).decode('mac_roman') if 0xF000 <= o <= 0xF0FF else c


FONT = vector.profile(
    NOTEHEADS=NOTEHEADS, RESTS=RESTS, ACCID=ACCID, ACC_PAREN='', CLEFS=CLEFS,
    TIME_DIGITS=TIME_DIGITS, TIME_SYMBOLS=TIME_SYMBOLS, TIME_PLUS='+', FLAGS=FLAGS, DOT=DOT, TUPLET_DIGITS={},
    ARTIC=ARTIC, DYN=DYN, IGNORED=set(' ()'), MET_NOTES={}, MET_DOT='\0', BRACE_GLYPHS='', DYN_EXTRA='() ',
    decode=decode,
    # symbols of other fonts (e.g. the system separator) are not text
    text_filter=lambda s: not all(0xF000 <= ord(c) <= 0xF0FF for c in s["text"].strip()))
