"""Harvest glyph signatures (`fonts.shapes`) from PDFs into the packaged library, `src/ungrave/fonts/data/<family>.shapes.json`.

Usage: python scripts/harvest_shapes.py in.pdf [...] [-o FOLDER]
       python scripts/harvest_shapes.py --font FONT.ttf --family F [-o FOLDER]
Each PDF is read with the profile of its detected backend, under the family its music font is (`fonts.identify`);
PDFs without a family (Encore, renumbered fonts, scans) are skipped. Only signatures go in the file (box and coarse
grid of each glyph, not its outline), one file per family, keyed by character: no PDF names. The user's own library is not
read or changed (UNGRAVE_DATA is emptied).
With --font, from a legacy music font file of the Maestro layout instead (MakeMusic's installer: Maestro, Petrucci,
Engraver Font Set, Jazz, Broadway Copyist): each entry of the family (its own and inherited, as the tables read it),
drawn by the font at its byte (scripts/check_legacy.py), when the font draws something there. A font program gives
the signatures a PDF embedding it gives: they are made by the same code from the same outlines.
"""
import argparse
import os
import pathlib
import sys

os.environ['UNGRAVE_DATA'] = ''
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ungrave import detect, fonts, profile_for  # noqa: E402
from ungrave.fonts import shapes  # noqa: E402


def from_font(path, family, folder):
    """Adds the signatures of a family's characters drawn by a legacy font file; the number of new ones."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import check_legacy
    from ungrave.fonts import tables
    font = check_legacy.Font(path)
    file = pathlib.Path(folder) / f'{family}{shapes.SUFFIX}'
    lib = shapes._read(file)
    new = 0
    for sec, vals in tables.raw(family).items():
        if sec not in tables.ROLES and sec != 'symbol':
            continue
        for key in vals:
            b = check_legacy.key_byte(key)
            sig = font.sig(check_legacy.legacy_glyph(font, b)) if b is not None else None
            if sig is None:
                continue
            c = tables.char(key) if key.startswith('U+') else key
            if not any(shapes.same(sig, t) for t in lib.get(c, [])):
                lib.setdefault(c, []).append(sig)
                new += 1
    shapes.write(file, lib)
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('pdf', nargs='*')
    ap.add_argument('-o', default=str(shapes.PACKAGED), help='the folder of the shapes files (default: the packaged data folder)')
    ap.add_argument('--font', help='a legacy font file (Maestro layout) instead of PDFs')
    ap.add_argument('--family', help='with --font: the family whose characters it draws')
    a = ap.parse_args()
    if a.font:
        print(f"{from_font(a.font, a.family, a.o):4} new  {a.family:16} {pathlib.Path(a.font).name}")
        return
    import pymupdf
    for pdf in a.pdf:
        doc = pymupdf.open(pdf)
        family, name = fonts.identify(doc), detect(pdf)
        fnt = profile_for(pdf, name) if family and name not in (None, 'encore') else None
        if fnt is None:
            print(f"skipped (no family): {pathlib.Path(pdf).name}")
            continue
        n = shapes.learn(doc, fnt, family, folder=a.o)
        print(f"{n:4} new  {family:16} {pathlib.Path(pdf).name}")


if __name__ == '__main__':
    main()
