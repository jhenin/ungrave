"""Convert vector PDF scores to MusicXML by reading their glyphs and paths (no OCR).

Each supported source (notation program that produced the PDF) is a backend module
exposing `detect(doc) -> bool` and `convert(src, dst, first_page, last_page) -> warnings`.
"""
import pymupdf

from . import capella, encore, finale, musescore, sibelius

__version__ = "0.1.0"

BACKENDS = {"encore": encore, "musescore": musescore, "finale": finale, "sibelius": sibelius,
            "capella": capella}


class UnsupportedPDF(Exception):
    pass


def detect(src):
    """Name of the backend that recognises this PDF, or None."""
    doc = pymupdf.open(src)
    return next((name for name, mod in BACKENDS.items() if mod.detect(doc)), None)


def convert(src, dst, first_page=None, last_page=None, source=None):
    """Convert `src` (PDF) to `dst` (MusicXML). `source` forces a backend (e.g. "encore");
    by default it is detected from the PDF. Returns the list of warnings."""
    name = source or detect(src)
    if name is None:
        raise UnsupportedPDF(f"{src}: no backend recognises this PDF "
                             f"(supported: {', '.join(BACKENDS)})")
    return BACKENDS[name].convert(src, dst, first_page, last_page)


__all__ = ["convert", "detect", "BACKENDS", "UnsupportedPDF"]
