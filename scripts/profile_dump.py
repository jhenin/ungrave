"""Dump the font profile a PDF is read with, as behaviour rather than names, so that a refactoring of how
profiles are built can be checked: the same dump before and after means the same reading.

Usage: python scripts/profile_dump.py in.pdf [...] [-o DIR]
Prints (or writes DIR/<name>.json): the backend; every attribute of the profile (tables as values, hooks by
qualified name); `decode` applied to every (font, character) the PDF's text uses; the text spans
`text_filter` drops. Encore has no profile (its reader is its own): only the backend is printed.
"""
import argparse
import json
import pathlib
import sys

import pymupdf

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ungrave import BACKENDS, detect  # noqa: E402


def profile_of(src, backend):
    """The profile `backend` reads `src` with, or None (Encore)."""
    mod = BACKENDS[backend]
    if backend == 'lilypond':
        from ungrave import lilypond, vector
        return vector.profile(lilypond.LILYPOND, decode=lilypond.make_decode(pymupdf.open(src)))
    return getattr(mod, 'PROFILE', None)


def plain(v):
    """A JSON-able, order-independent form of a profile attribute."""
    if callable(v):
        return f"{getattr(v, '__module__', '?')}.{getattr(v, '__qualname__', repr(v))}"
    if isinstance(v, dict):
        return {repr(k): plain(x) for k, x in sorted(v.items(), key=lambda kv: repr(kv[0]))}
    if isinstance(v, (set, frozenset)):
        return sorted(repr(x) for x in v)
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return repr(v)


def dump(src):
    backend = detect(src)
    out = {'backend': backend}
    fnt = profile_of(src, backend) if backend else None
    if fnt is None:
        return out
    attrs = vars(fnt)
    out['attrs'] = {k: plain(v) for k, v in sorted(attrs.items()) if k not in ('decode', 'text_filter')}
    doc = pymupdf.open(src)
    chars, spans = set(), []
    for page in doc:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for c in s["chars"]:
                        chars.add((s["font"].split('+')[-1], s["font"], c["c"]))
                    spans.append(s)
    dec = fnt.decode
    out['decode'] = sorted(f"{f}|U+{ord(c):04X}->{dec(c, full) if dec else c!r}" for f, full, c in chars) \
        if dec else None
    if fnt.text_filter:
        dropped = []
        for s in spans:
            txt = "".join(c["c"] for c in s["chars"])
            sd = dict(font=s["font"], text=txt, flags=s["flags"],
                      chars=[(c["c"], c["origin"][0], c["bbox"][2]) for c in s["chars"]])
            if txt.strip() and not fnt.text_filter(sd):
                dropped.append(f"{s['font'].split('+')[-1]}|{txt!r}")
        out['text_filter_drops'] = sorted(dropped)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('pdfs', nargs='+')
    ap.add_argument('-o', '--outdir')
    a = ap.parse_args()
    for src in a.pdfs:
        d = dump(src)
        text = json.dumps(d, indent=1, ensure_ascii=False, sort_keys=True)
        if a.outdir:
            p = pathlib.Path(a.outdir)
            p.mkdir(parents=True, exist_ok=True)
            (p / (pathlib.Path(src).stem + '.json')).write_text(text, encoding='utf-8')
            print(f"{src}: {d['backend']}")
        else:
            print(text)


if __name__ == '__main__':
    main()
