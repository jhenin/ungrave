"""Finale backend: PDFs printed from Finale (seen: Finale 2019 / v27 through "Microsoft: Print To PDF"),
music font Maestro.

The drawing conventions are close to MuseScore's (stroked staff lines, stems and barlines, filled
beams, filled lens-shaped ties), so this backend runs the `vector` pipeline with its own glyph table
and a few hooks (see vector.BASE):
- Maestro is a symbol font: its characters come as U+F000 + the font's byte, which is decoded as
  Mac Roman to get the usual Maestro/Sonata characters ('œ' black notehead, '&' treble clef...).
- Stems and barlines are lines of the same width: a barline covers a whole staff and has no notehead
  at either end (`vector.same_width_verticals`).
- Two voices on a staff (Finale layers): the first voice has its stems up and its rests above the
  staff center, the second its stems down and its rests below.
"""
import re

from . import vector
from .fonts import maestro
from .fonts.maestro import (ACCID, ARTIC, CLEFS, DOT, DYN, FLAGS, NOTEHEADS, RESTS,  # noqa: F401 (re-exported)
                            TIME_DIGITS, TIME_SYMBOLS, decode)

MAESTRO = vector.profile(
    maestro.FONT, text_tuplets=False, verticals=vector.same_width_verticals, voices=vector.layer_voices,
    # dynamics are placed below their staff by default (about 4 sp under it, as far above the next one)
    dyn_above_bias=0.5,
    LYRIC_HYPHEN_SPLIT=True)
PROFILE = MAESTRO


def detect(doc):
    """True for a PDF from Finale: a '.musx'/'.mus' file in the title (also "Finale NotePad 2002 -
    [x.mus]") or Finale creator, and Maestro noteheads (U+F000 + byte, or Mac Roman text in a font
    named Maestro: Finale 2002 through a PostScript driver)."""
    meta = doc.metadata or {}
    named = any('finale' in (meta.get(k) or '').lower() for k in ('creator', 'producer')) \
        or re.search(r'\.musx?\b', (meta.get('title') or '').lower())
    if not named:
        return False
    for page in list(doc)[:2]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    maestro = 'maestro' in s["font"].lower()
                    if any(decode(c["c"]) in NOTEHEADS and (maestro or ord(c["c"]) >= 0xF000) for c in s["chars"]):
                        return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=MAESTRO)
