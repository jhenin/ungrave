"""MuseScore backend: PDFs exported from MuseScore (3/4), music font with standard SMuFL codepoints
(Leland, Bravura, ...).

The pipeline is `vector`'s; this module gives the SMuFL glyph tables and MuseScore's conventions:
barlines thicker than stems, tuplet numbers as italic text with bracket halves, lyric hyphens drawn as
short lines, brackets as a thick line.
"""
import collections

from . import vector
from .fonts import smufl
from .fonts.smufl import (ACC_PAREN, ACCID, ARTIC, CLEFS, DOT, DYN, FLAGS, IGNORED,  # noqa: F401 (re-exported)
                          MET_DOT, MET_NOTES, NOTEHEADS, RESTS, TIME_DIGITS, TIME_SYMBOLS, TUPLET_DIGITS)

SMUFL = vector.profile(
    smufl.FONT,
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
