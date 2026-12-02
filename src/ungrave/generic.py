"""Generic backend: a PDF read through its music font family alone, for a family with no backend of its own
(one defined by a data file, `fonts/data/<family>.toml` with a [font] section).

It never claims a PDF by its metadata: `detect_why` sends here a PDF whose family `fonts.identify` finds and
`FAMILY_BACKENDS` doesn't name. The family's font attributes are read over the drawing habits of the program its
[font] names (`program`), or `vector.BASE`'s ('generic'); see `fonts.generic.profile`.
"""
import pymupdf

from . import fonts, vector
from .common import UnsupportedPDF


def detect(doc):
    """Never: this backend is chosen by the music font family (`detect_why`) or `-s generic`."""
    return False


def profile_for(doc):
    """The profile this PDF is read with: its family's (`fonts.identify`)."""
    family = fonts.identify(doc)
    if family is None:
        raise UnsupportedPDF(f"{doc.name}: no known music font family (`ungrave-glyphs` diagnoses it)")
    return fonts.generic.profile(family, doc)


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=profile_for(pymupdf.open(src)))
