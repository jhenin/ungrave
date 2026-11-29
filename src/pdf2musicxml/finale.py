"""Finale backend: PDFs printed from Finale (seen: Finale 2019 / v27 through "Microsoft: Print To PDF"),
music font Maestro.

The drawing conventions are close to MuseScore's (stroked staff lines, stems and barlines, filled
beams, filled lens-shaped ties), so this backend runs the `vector` pipeline with its own glyph table
and a few hooks (see vector.BASE):
- Maestro is a symbol font: its characters come as U+F000 + the font's byte, which is decoded as
  Mac Roman to get the usual Maestro/Sonata characters ('œ' black notehead, '&' treble clef...).
- Stems and barlines are lines of the same width: a barline covers a whole staff and has no notehead
  at either end.
- Two voices on a staff (Finale layers): the first voice has its stems up and its rests above the
  staff center, the second its stems down and its rests below.
"""
from fractions import Fraction as F

from . import vector

NOTEHEADS = {'œ': 'black', '˙': 'half', 'w': 'whole', 'W': 'breve'}
RESTS = {'∑': F(4), 'Ó': F(2), 'Œ': F(1), '‰': F(1, 2), '≈': F(1, 4), '®': F(1, 8), 'Ù': F(1, 16)}
ACCID = {'b': -1, 'n': 0, '#': 1, 'Ü': 2, 'º': -2}
CLEFS = {'&': 'treble', 'V': 'treble8', '?': 'bass', 'B': 'c'}
TIME_DIGITS = {str(i): i for i in range(10)}
TIME_SYMBOLS = {'c': (4, 4, 'common'), 'C': (2, 2, 'cut')}
FLAGS = {'j': 1, 'J': 1, 'r': 2, 'R': 2, 'Â': 3, 'Ù': 3}
ARTIC = {'>': 'accent', '.': 'staccato', '-': 'tenuto', '^': 'marcato', 'U': 'fermata', 'u': 'fermata-below',
         ',': 'breath'}
DYN = {'p': 'p', 'f': 'f', 'π': 'pp', 'ƒ': 'ff', 'P': 'mp', 'F': 'mf', 'S': 'sf', 'Z': 'fz', 'm': 'm',
       'z': 'z', 's': 's', 'r': 'r'}
DOT = '.'


def decode(c, font=None):
    o = ord(c)
    return bytes([o - 0xF000]).decode('mac_roman') if 0xF000 <= o <= 0xF0FF else c


def verticals(vl, staves, sp, mus):
    """Stems and barlines (same line width in Finale): a barline covers a whole staff and has no
    notehead at either end."""
    heads = [g for g in mus if g.c in NOTEHEADS]
    stems, barls = [], []
    for v in vl:
        x, y0, y1, w = v
        bar = any(st.x0 - 0.5 <= x <= st.x1 + 0.5 and y0 <= st.top + 0.2 * st.sp and y1 >= st.yb - 0.2 * st.sp
                  for st in staves)
        if bar and any((abs(x - g.x) < 0.8 or abs(x - g.bbox[2]) < 0.8)
                       and (abs(g.y - y0) < 0.6 * sp or abs(g.y - y1) < 0.6 * sp) for g in heads):
            bar = False
        if bar:
            barls.append(v)
        elif y1 - y0 > 1.5 * sp:
            stems.append(v)
    return stems, barls


MAESTRO = vector.profile(
    NOTEHEADS=NOTEHEADS, RESTS=RESTS, ACCID=ACCID, ACC_PAREN='', CLEFS=CLEFS,
    TIME_DIGITS=TIME_DIGITS, TIME_SYMBOLS=TIME_SYMBOLS, FLAGS=FLAGS, DOT=DOT, TUPLET_DIGITS={},
    ARTIC=ARTIC, DYN=DYN, IGNORED=set(' ()'), MET_NOTES={}, MET_DOT='\0', BRACE_GLYPHS='', DYN_EXTRA='() ',
    decode=decode, text_tuplets=False, verticals=verticals, voices=vector.layer_voices,
    # dynamics are placed below their staff by default (about 4 sp under it, as far above the next one)
    dyn_above_bias=0.5,
    # symbols of other fonts (e.g. the system separator) are not text
    text_filter=lambda s: not all(0xF000 <= ord(c) <= 0xF0FF for c in s["text"].strip()))
PROFILE = MAESTRO


def detect(doc):
    """True for a PDF from Finale: '.musx'/'.mus' title or Finale creator, and Maestro noteheads."""
    meta = doc.metadata or {}
    named = any('finale' in (meta.get(k) or '').lower() for k in ('creator', 'producer')) \
        or (meta.get('title') or '').lower().endswith(('.musx', '.mus'))
    if not named:
        return False
    for page in list(doc)[:2]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if sum(decode(c["c"]) in NOTEHEADS and ord(c["c"]) >= 0xF000 for c in s["chars"]) >= 1:
                        return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=MAESTRO)
