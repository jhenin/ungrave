"""The web app's Python side (runs in Pyodide, called by worker.js): a conversion with its proof, the proof's
pages as images on request, and the hints the desktop app would give, worded for the browser."""
import os
import re
import traceback

os.environ['UNGRAVE_DATA'] = ''  # no user glyph data: glyphs are taught in the desktop app
import pymupdf  # noqa: E402
import ungrave  # noqa: E402
from ungrave import common  # noqa: E402

_proof = None


def backends():
    return list(ungrave.BACKENDS)


def version():
    return ungrave.__version__


def preload():
    """Imports a conversion needs later (music21 takes seconds): run while the page waits for a file."""
    import music21  # noqa: F401
    from ungrave import common, vector  # noqa: F401


def unsupported_hint(pdf):
    """What the browser can say about a PDF no backend reads: the diagnosis of its music font."""
    try:
        from ungrave.glyphs import diagnose
        d = diagnose(pdf)
    except Exception as e:  # (a hint must never hide the error itself)
        return f"(no diagnosis: {type(e).__name__}: {e})"
    out = f"Diagnosis: {d.step}"
    if d.font:
        out += f" (music font {d.font}" + (f", like {d.family}" if d.family else '') + ")"
    if d.proposal:
        out += f": {d.proposal[0]}"
    if d.step not in ('rasterized', 'family'):
        out += "\nThe desktop app can be taught this font's symbols (its Glyphs panel)."
    return out


def glyph_hint(warnings):
    """A note when unknown glyphs were met, else ''."""
    kinds = {m.group(1) for w in warnings for m in [re.search(r'unknown glyph (\S+)', w)] if m}
    if not kinds:
        return ''
    if warnings and warnings[0].startswith(ungrave.SHAPES_SOURCE):
        return (f"{len(kinds)} kind(s) of glyph matched no known shape: this PDF numbers its music font's "
                "characters its own way.")
    return (f"{len(kinds)} kind(s) of unknown glyph were not read. The desktop app shows what they may be and "
            "can be taught them (its Glyphs panel).")


def convert(pdf, first, last, source, breaks):
    """`pdf`: the file's path. Returns a dict: warnings, hint, the .mxl/.musicxml/proof paths and the number
    of proof pages; or `error` (and `hint` for an unsupported PDF)."""
    global _proof
    if _proof is not None:
        _proof.close()
        _proof = None
    out, xml, proof = '/tmp/out.mxl', '/tmp/out.musicxml', '/tmp/proof.pdf'
    for f in (out, xml, proof):
        if os.path.exists(f):
            os.remove(f)
    try:
        warnings = ungrave.convert(pdf, out, first or None, last or None, source=source or None,
                                   breaks=breaks, proof=proof, overwrite=True)
    except ungrave.UnsupportedPDF as e:
        return {'error': str(e).replace(pdf + ': ', ''), 'hint': unsupported_hint(pdf)}
    except Exception:
        return {'error': traceback.format_exc()}
    with open(xml, 'w', encoding='utf-8') as f:
        f.write(common.read_musicxml(out))
    _proof = pymupdf.open(proof)
    return {'warnings': list(warnings), 'hint': glyph_hint(warnings), 'mxl': out, 'musicxml': xml,
            'proof': proof, 'pages': len(_proof),
            'sizes': [(p.rect.width, p.rect.height) for p in _proof]}


def page_png(i, zoom):
    """Page `i` (from 0) of the last proof, as PNG bytes."""
    return _proof[i].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes('png')
