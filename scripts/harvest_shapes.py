"""Harvest glyph signatures (`fonts.shapes`) from PDFs into the packaged library, `src/ungrave/fonts/data/<family>.shapes.json`.

Usage: python scripts/harvest_shapes.py in.pdf [...] [-o FOLDER]
Each PDF is read with the profile of its detected backend, under the family its music font is (`fonts.identify`);
PDFs without a family (Encore, renumbered fonts, scans) are skipped. Only signatures go in the file (box and coarse
grid of each glyph, not its outline), one file per family, keyed by character: no PDF names. The user's own library is not
read or changed (UNGRAVE_DATA is emptied).
"""
import argparse
import os
import pathlib
import sys

os.environ['UNGRAVE_DATA'] = ''
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ungrave import detect, fonts, profile_for  # noqa: E402
from ungrave.fonts import shapes  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('pdf', nargs='+')
    ap.add_argument('-o', default=str(shapes.PACKAGED), help='the folder of the shapes files (default: the packaged data folder)')
    a = ap.parse_args()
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
