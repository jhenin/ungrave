"""One conversion for the GUI, in a process of its own: backend profiles are built when their modules are
imported, so glyphs just taught are read only by a fresh process (it also makes a conversion cancellable).

    python -m ungrave.gui.worker JSON-ARGS

JSON-ARGS: {"pdf", "dst", "proof", "first", "last", "source", "breaks"}. Prints one JSON line (`run`'s result).
"""
import json
import re
import sys
import traceback


def unknown_glyphs(warnings):
    """The kinds of unknown glyph the warnings name (as `cli.hint_warnings` finds them)."""
    return sorted({m.group(1) for w in warnings for m in [re.search(r'unknown glyph (\S+)', w)] if m})


def run(pdf, dst, proof=None, first=None, last=None, source=None, breaks=False):
    """{'ok': True, 'warnings': [{'text', 'places': [[page, [x0, y0, x1, y1]]...]}], 'unknown': [...],
    'first': first page} or {'ok': False, 'error', 'unsupported': bool, 'diagnosis': text, 'step'}.
    Places are where `proof.locate` finds each warning, in the source page's points (the proof page shows
    the source page at its own size, at its top left)."""
    from .. import UnsupportedPDF, convert
    from ..proof import locate
    try:
        warnings = convert(pdf, dst, first, last, source=source, breaks=breaks, proof=proof, overwrite=True)
    except UnsupportedPDF as e:
        out = {'ok': False, 'error': str(e), 'unsupported': True}
        try:
            from ..glyphs import diagnose
            d = diagnose(pdf)
            out.update(diagnosis=d.text(), step=d.step)
        except Exception as e2:  # (the diagnosis must not hide the error)
            out.update(diagnosis=f"(no diagnosis: {type(e2).__name__}: {e2})", step=None)
        return out
    except Exception as e:
        return {'ok': False, 'error': f"{type(e).__name__}: {e}", 'unsupported': False,
                'trace': traceback.format_exc()}
    geo = getattr(warnings, 'geometry', None) or {'systems': {}, 'measures': {}}
    items = []
    for w in warnings:
        places = locate(w, geo) if not w.startswith('header:') else []
        items.append({'text': w, 'places': [[pg, list(box)] for pg, box in places]})
    # (a PDF read by its glyphs' shapes numbers its characters its own way: they can't be taught by code)
    from .. import SHAPES_SOURCE
    shaped = bool(warnings) and warnings[0].startswith(SHAPES_SOURCE)
    return {'ok': True, 'warnings': items, 'unknown': [] if shaped else unknown_glyphs(warnings), 'first': first or 1}


def main(argv=None):
    args = json.loads((argv or sys.argv[1:])[0])
    print(json.dumps(run(**args)), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
