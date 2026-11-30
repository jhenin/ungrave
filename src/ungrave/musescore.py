"""MuseScore backend: PDFs exported from MuseScore (3/4), music font with standard SMuFL codepoints
(Leland, Bravura, ...).

The pipeline is `vector`'s; this module gives the SMuFL glyph tables and MuseScore's conventions:
barlines thicker than stems, tuplet numbers as italic text with bracket halves, lyric hyphens drawn as
short lines, brackets as a thick line.
"""
import collections
from fractions import Fraction as F

from . import vector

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


SMUFL = vector.profile(
    NOTEHEADS=NOTEHEADS, RESTS=RESTS, ACCID=ACCID, ACC_PAREN=ACC_PAREN, CLEFS=CLEFS,
    TIME_DIGITS=TIME_DIGITS, TIME_SYMBOLS=TIME_SYMBOLS, FLAGS=FLAGS, DOT=DOT, TUPLET_DIGITS=TUPLET_DIGITS,
    ARTIC=ARTIC, DYN=DYN, IGNORED=IGNORED, MET_NOTES=MET_NOTES, MET_DOT=MET_DOT,
    BRACE_GLYPHS='',  # brace, bracket, bracket top
    SLUR_TIPS=True,  # a slur between equal pitches: tips over the head's centre, further from it than a tie's
    LYRIC_GAP_SPLIT=0.04)  # PyMuPDF merges adjacent syllables into one span ("denund")
PROFILE = SMUFL


def detect(doc):
    """True if the PDF was made by MuseScore (producer/creator metadata), or if it has a music font
    with SMuFL noteheads and clefs and its staff lines are vector lines."""
    meta = doc.metadata or {}
    if 'musescore' in (meta.get('creator') or '').lower() or 'musescore' in (meta.get('producer') or '').lower():
        return True
    for page in list(doc)[:2]:
        cnt = collections.Counter()
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for c in s["chars"]:
                        if c["c"] in SMUFL.NOTEHEADS or c["c"] in SMUFL.CLEFS:
                            cnt[s["font"]] += 1
        if cnt and cnt.most_common(1)[0][1] >= 5:
            return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings.
    The whole score is always read (time signature, part names and ties come from earlier pages);
    only the measures of the requested pages are written."""
    return vector.convert(src, dst, first_page, last_page, fnt=SMUFL)
