"""Encore backend: PDFs printed from Encore (seen: Encore 2012 through RAD PDF, Microsoft Print to PDF and PrimoPDF).

Encore draws almost everything with glyphs of its music font (Sonata's layout: fonts/data/sonata.toml): staff lines
are '=' segments (five lines each, origin on the bottom line), stems stacked segment glyphs, barlines 'l' segments
repeated down the system, the system bracket '[' pieces. `extract.read_page` reads those glyphs' ink as lines
(`LINE_GLYPHS`, `extract.glyph_lines`), so the shared reading does the rest. Encore's own habits:
- Ties and slurs are stroked curves, each drawn as two halves, twice (`STROKED_ARCS`); a tie's body may be filled
  too (not a beam).
- Up- and down-stem noteheads are different glyphs; a flag's origin is its notehead's (`FLAG_AT_HEAD`, [font]).
- Dynamics stand on their staff's top line (their origin inside the staff).
"""
import collections

from . import vector
from .fonts import tables

# Encore's drawing habits for the `vector` reading (the font's attributes come from fonts/data/sonata.toml)
PROFILE = vector.profile(vector.BASE, STROKED_ARCS=True)

STAFF = '='  # five staff lines, one segment of a staff


def detect(doc):
    """True for a PDF from Encore: its title starting "Encore:" or naming a .enc file, or a font drawing staff lines
    as glyphs ('=' segments with noteheads beside them)."""
    title = ((doc.metadata or {}).get('title') or '').strip()
    if title.startswith('Encore:') or title.lower().endswith('.enc'):
        return True
    heads = set(tables.raw('sonata').get('notehead', {})) | set(tables.raw('maestro').get('notehead', {}))
    for page in list(doc)[:3]:
        counts = collections.Counter()
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for c in s["chars"]:
                        ch = c["c"]
                        if 0xF000 <= ord(ch) <= 0xF0FF:  # (a symbol font: U+F000 + byte, Mac Roman)
                            ch = bytes([ord(ch) - 0xF000]).decode('mac_roman')
                        if ch == STAFF or ch in heads:
                            counts[(s["font"], ch == STAFF)] += 1
        if any(counts[(f, True)] >= 10 and counts[(f, False)] >= 1 for f, _ in counts):
            return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    from . import profile_for
    return vector.convert(src, dst, first_page, last_page, fnt=profile_for(src, 'encore'))
