"""What the page's worker calls: a conversion with its proof, and the proof's pages as images."""
import os
import traceback

os.environ['UNGRAVE_DATA'] = ''  # no user glyph data (none can be taught here)
import pymupdf
import ungrave
from ungrave import common


def backends():
    return list(ungrave.BACKENDS)


def convert(pdf, first, last, source, breaks, zoom):
    """`pdf`: the uploaded file's path. Returns a dict: warnings, the .mxl and .musicxml paths, the proof
    PDF's path and its pages as PNG files; or `error` (and `hint` for an unsupported PDF)."""
    out, proof = '/tmp/out.mxl', '/tmp/proof.pdf'
    for f in (out, proof):
        if os.path.exists(f):
            os.remove(f)
    try:
        warnings = ungrave.convert(pdf, out, first or None, last or None, source=source or None,
                                   breaks=breaks, proof=proof, overwrite=True)
    except ungrave.UnsupportedPDF as e:
        hint = ''
        try:
            from ungrave.cli import hint_unsupported
            hint = hint_unsupported(pdf) or ''
        except Exception:
            pass
        return {'error': str(e), 'hint': hint}
    except Exception:
        return {'error': traceback.format_exc()}
    with open('/tmp/out.musicxml', 'w', encoding='utf-8') as f:
        f.write(common.read_musicxml(out))
    pages = []
    doc = pymupdf.open(proof)
    for i, page in enumerate(doc):
        name = f'/tmp/proof-{i}.png'
        page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(name)
        pages.append(name)
    return {'warnings': list(warnings), 'mxl': out, 'musicxml': '/tmp/out.musicxml', 'proof': proof,
            'pages': pages}
