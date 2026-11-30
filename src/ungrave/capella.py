"""Capella backend: PDFs printed from Capella (seen: a .capx score through the Bullzip PDF printer).

Same drawing ideas as the other `vector` backends, with Capella's own conventions:
- The music font is embedded as anonymous TrueType subsets (TT12o00, TT14o00...: one per staff size),
  in Capella's own encoding of plain Latin-1 codes ('Â' black notehead, 'A' treble clef, 'K' quarter
  rest...). The subset names change from PDF to PDF, so every font holding noteheads is a music font.
- Stems and barlines are thin filled rectangles of the same width (told apart geometrically).
- Ties and slurs are filled-and-stroked lens shapes starting with a short end cap.
"""
from . import vector
from .fonts import capella
from .fonts.capella import (ACCID, ARTIC, CLEF8, CLEFS, DOT, DYN, FLAGS, NOTEHEADS, RESTS,  # noqa: F401
                            TIME_DIGITS)

CAPELLA = vector.profile(
    capella.FONT, text_tuplets=False,
    LYRIC_DASH_HYPHEN=True,  # "A-" then "mor": the hyphen is typed at the end of the syllable
    verticals=vector.same_width_verticals, voices=vector.layer_voices)
PROFILE = CAPELLA


def detect(doc):
    """True for a PDF from Capella: a .cap/.capx title, or Capella named as creator or producer."""
    meta = doc.metadata or {}
    return (meta.get('title') or '').lower().endswith(('.cap', '.capx')) or any(
        'capella' in (meta.get(k) or '').lower() for k in ('creator', 'producer'))


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=CAPELLA)
