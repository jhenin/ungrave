"""Convert vector PDF scores to MusicXML by reading their glyphs and paths (no OCR).

Each supported source (notation program that produced the PDF) is a backend module
exposing `detect(doc) -> bool` and `convert(src, dst, first_page, last_page) -> warnings`.
"""
import os

import pymupdf

from . import capella, common, encore, finale, lilypond, musescore, sibelius
from .common import UnsupportedPDF

__version__ = "0.1.0"

BACKENDS = {"encore": encore, "musescore": musescore, "finale": finale, "sibelius": sibelius,
            "capella": capella, "lilypond": lilypond}


def detect(src):
    """Name of the backend that recognises this PDF, or None."""
    doc = pymupdf.open(src)
    return next((name for name, mod in BACKENDS.items() if mod.detect(doc)), None)


def ours(path):
    """Whether the file at `path` was written by ungrave (a MusicXML file whose encoding names it, or a
    proof PDF made by it): such a file may be overwritten."""
    try:
        if str(path).lower().endswith('.pdf'):
            return (pymupdf.open(path).metadata or {}).get('creator', '').startswith('ungrave')
        head = common.read_musicxml(path)[:3000]
    except Exception:
        return False
    return '<software>ungrave' in head


def convert(src, dst, first_page=None, last_page=None, source=None, breaks=True, proof=None,
            overwrite=False):
    """Convert `src` (PDF) to `dst` (MusicXML: compressed if it ends in .mxl, else plain). `source`
    forces a backend (e.g. "encore"); by default it is detected from the PDF. `breaks=False` leaves
    out the source's system and page breaks. `proof`: a PDF file to write with each source page, its
    warnings marked, next to the result's rendering (see `proof.make_proof`), laid out like the source
    even with `breaks=False`. An existing `dst` or
    `proof` not written by ungrave (e.g. the MusicXML exported with the PDF, often named alike) is
    not replaced unless `overwrite`: FileExistsError. Returns the list of warnings."""
    if not overwrite:
        for path in (dst, proof):
            if path and os.path.exists(path) and not ours(path):
                raise FileExistsError(f"{path} exists and was not written by ungrave; not replaced")
    name = source or detect(src)
    if name is None:
        raise UnsupportedPDF(f"{src}: no backend recognises this PDF "
                             f"(supported: {', '.join(BACKENDS)})")
    warnings = BACKENDS[name].convert(src, dst, first_page, last_page)
    if proof:
        # made before the breaks are removed: the proof follows the source's pages whatever `breaks`
        from .proof import make_proof
        make_proof(src, dst, warnings, proof, first_page, last_page)
    if not breaks:
        common.save_musicxml(dst, common.strip_breaks(common.read_musicxml(dst)))
    return warnings


__all__ = ["convert", "detect", "ours", "BACKENDS", "UnsupportedPDF"]
