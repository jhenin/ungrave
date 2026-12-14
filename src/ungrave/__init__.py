"""Convert vector PDF scores to MusicXML by reading their glyphs and paths (no OCR).

Each supported source (notation program that produced the PDF) is a backend module
exposing `detect(doc) -> bool` and `convert(src, dst, first_page, last_page) -> warnings`.
"""
import functools
import gc
import os

import pymupdf

from . import capella, encore, finale, fonts, generic, lilypond, musescore, musicxml, sibelius
from .common import UnsupportedPDF

try:  # written by setuptools-scm from the git tag when the package is built or installed
    from ._version import __version__
except ImportError:  # a source tree never installed
    __version__ = "0+unknown"

# (in the order they are tried: Encore after those named by the PDF's metadata, for it looks at what the fonts draw, and "=" and "w"
# of a text font may pass for its staff lines and noteheads)
BACKENDS = {"musescore": musescore, "finale": finale, "sibelius": sibelius, "capella": capella, "lilypond": lilypond,
            "encore": encore, "generic": generic}


# the backend built on each font family (`fonts.identify`): for a PDF no backend claims, e.g. one whose
# printer driver replaced the program's name in its metadata. Any other family (a data file with a [font]
# section) goes to the `generic` backend.
FAMILY_BACKENDS = {"maestro": "finale", "opus": "sibelius", "smufl": "musescore", "emmentaler": "lilypond",
                   "capella": "capella", "sonata": "encore"}


# each vector backend's own music font family
OWN_FAMILY = {backend: family for family, backend in FAMILY_BACKENDS.items()}


def font_family(src, backend):
    """The music font family of `src` when it is not `backend`'s own (MuseScore 2's MScore under the musescore
    backend, claimed by the metadata), else None: the PDF is then read with that family's font attributes over
    the backend's habits (`profile_for`)."""
    if backend not in OWN_FAMILY:
        return None
    fam = fonts.identify(pymupdf.open(src))
    return fam if fam and fam != OWN_FAMILY[backend] else None


# the backends whose music font is a family defined by its data file alone (fonts/data/<family>.toml)
DATA_FAMILIES = {"musescore": "smufl", "finale": "maestro", "capella": "capella", "encore": "sonata"}


def detect_why(src):
    """(backend name or None, font family or None): the backend that recognises this PDF; if none does,
    the one built on its music font family, found from the fonts' content alone (then the family is
    returned too)."""
    doc = pymupdf.open(src)
    name = next((name for name, mod in BACKENDS.items() if mod.detect(doc)), None)
    if name is not None:
        return name, None
    family = fonts.identify(doc)
    return (FAMILY_BACKENDS.get(family, 'generic') if family else None), family


def profile_for(src, backend=None):
    """The font profile a vector backend reads `src` with (`backend`, or the detected one), or None (no backend
    recognises the PDF). LilyPond's depends on the PDF (its glyph names)."""
    backend = backend or detect(src)
    if backend is None:
        return None
    if backend == 'lilypond':
        from . import vector
        return vector.profile(lilypond.LILYPOND, decode=lilypond.make_decode(pymupdf.open(src)))
    if backend == 'generic':
        return generic.profile_for(pymupdf.open(src))
    other = font_family(src, backend)
    if other:
        return fonts.generic.profile(other, pymupdf.open(src), backend)
    fam = DATA_FAMILIES.get(backend)
    if fam:
        # (the font's attributes from the tables as they are now, over the program's habits: a backend's PROFILE
        # is built when it is imported, before glyphs taught since, e.g. in the GUI's process)
        from . import vector
        from .fonts import generic as data_family
        font = data_family.family_font(fam)
        return vector.profile(BACKENDS[backend].PROFILE, **{a: getattr(font, a) for a in data_family.FONT_ATTRS})
    return BACKENDS[backend].PROFILE


# the first warning of a PDF read by its glyphs' shapes (`read_by_shapes`): its unknown glyphs can't be taught by code
SHAPES_SOURCE = "source: its music font was renumbered by the PDF printer; read by its glyphs' shapes"


def read_by_shapes(src, dst, first_page, last_page):
    """Convert a PDF whose music font no table reads by recognising its glyphs' shapes (`fonts.shapes`):
    (backend name, the `shapes.Match`, warnings), or None when no family's shapes match."""
    from . import vector
    from .fonts import shapes
    doc = pymupdf.open(src)
    m = shapes.recognise(doc)
    if m is None:
        return None
    name = FAMILY_BACKENDS.get(m.family, 'generic')
    base = fonts.generic.profile(m.family, doc) if name == 'generic' else profile_for(src, name)
    fnt = vector.profile(base, decode=shapes.compose(m, base.decode))
    return name, m, vector.convert(src, dst, first_page, last_page, fnt=fnt)


def learn_shapes(src, name, first_page, last_page):
    """Record the shapes of the characters just read in the user's library (`fonts.shapes.learn`), under the family
    the music font is (by its content); never raises."""
    from .fonts import shapes, tables
    if tables.USER is None or name is None:
        return
    try:
        doc = pymupdf.open(src)
        family = fonts.identify(doc)
        fnt = profile_for(src, name)
        if family and fnt is not None:
            first = (first_page or 1) - 1
            last = min(last_page or len(doc), len(doc))
            shapes.learn(doc, fnt, family, range(first, last))
    except Exception as e:  # (learning is a side job: a conversion never fails for it)
        import logging
        logging.getLogger(__name__).warning('shapes not learned from %s: %s', src, e)


def detect(src):
    """Name of the backend that recognises this PDF (see `detect_why`), or None."""
    return detect_why(src)[0]


def ours(path):
    """Whether the file at `path` was written by ungrave (a MusicXML file whose encoding names it, or a
    proof PDF made by it): such a file may be overwritten."""
    try:
        if str(path).lower().endswith('.pdf'):
            return (pymupdf.open(path).metadata or {}).get('creator', '').startswith('ungrave')
        head = musicxml.read(path)[:3000]
    except Exception:
        return False
    return '<software>ungrave' in head


def without_gc(f):
    """`f` run without Python's cyclic garbage collector: a score is hundreds of thousands of objects alive until
    it is written, gone through again and again for nothing (a seventh of a conversion's time)."""
    @functools.wraps(f)
    def g(*args, **kwargs):
        on = gc.isenabled()
        gc.disable()
        try:
            return f(*args, **kwargs)
        finally:
            if on:
                gc.enable()
    return g


@without_gc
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
    from .fonts import userdata
    userdata.tidy_if_changed()  # (the user's glyph data the packaged data now holds alike, once per change of it)
    name, family = (source, None) if source else detect_why(src)
    shaped = None
    try:
        if name is None:
            raise UnsupportedPDF(f"{src}: no backend recognises this PDF "
                                 f"(supported: {', '.join(BACKENDS)})")
        other = font_family(src, name)
        if other:
            # (the metadata names the program, the music font another family than the program's usual one)
            from . import vector
            warnings = vector.convert(src, dst, first_page, last_page, fnt=profile_for(src, name))
            warnings.insert(0, f"source: {name}, its music font read as the {other} family")
        else:
            warnings = BACKENDS[name].convert(src, dst, first_page, last_page)
    except UnsupportedPDF:
        # (a music font whose codes say nothing, renumbered by the PDF printer: its glyphs' shapes may)
        shaped = None if source else read_by_shapes(src, dst, first_page, last_page)
        if shaped is None:
            raise
        name, family, warnings = shaped
    if shaped:
        m = family
        warnings.insert(0, f"{SHAPES_SOURCE} as {m.family} ({m.matched} of {m.total} characters)")
    elif not source:
        learn_shapes(src, name, first_page, last_page)
    if family and not shaped:
        # (the program's habits are then the backend's, unconfirmed)
        how = name if name != 'generic' else f"its family's data, with {fonts.generic.program(family)} habits"
        warnings.insert(0, f"source: not recognised; read as {how} from its music font ({family} family)")
    if proof:
        # made before the breaks are removed: the proof follows the source's pages whatever `breaks`
        from .proof import make_proof
        make_proof(src, dst, warnings, proof, first_page, last_page)
    if not breaks:
        musicxml.save(dst, musicxml.strip_breaks(musicxml.read(dst)))
    return warnings


__all__ = ["convert", "detect", "detect_why", "profile_for", "ours", "BACKENDS", "FAMILY_BACKENDS", "UnsupportedPDF"]
