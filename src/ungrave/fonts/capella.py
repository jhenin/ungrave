"""Capella's music font: embedded as anonymous TrueType subsets (TT12o00, TT14o00...: one per staff
size), in Capella's own encoding of plain Latin-1 codes ('Â' black notehead, 'A' treble clef, 'K' quarter
rest...). The subset names change from PDF to PDF, so every font holding noteheads is a music font. Dynamics
and fermatas are letters of a text font."""
from .. import vector
from . import tables

# the glyph tables: fonts/data/capella.toml (module names kept for the backends that import them)
_T = tables.load('capella')
NOTEHEADS, RESTS, ACCID, CLEFS, CLEF8 = _T['NOTEHEADS'], _T['RESTS'], _T['ACCID'], _T['CLEFS'], _T['CLEF8']
TIME_DIGITS, FLAGS, DOT, ARTIC, DYN = _T['TIME_DIGITS'], _T['FLAGS'], _T['DOT'], _T['ARTIC'], _T['DYN']

FONT = vector.profile(
    **_T,
    # dynamics and fermatas are letters of a text font (u = fermata)
    TEXT_SYMBOLS=r'^(?:[pfmszr]+|u)$', TEXT_SYMBOL_MAP={'u': 'U'},
    DOT_IN_BOX=(0.12, 0.035),  # the dot glyph's origin is at its note, the dot at the right of its box
    music_fonts_by_heads=3)
