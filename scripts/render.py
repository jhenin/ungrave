"""Render a MusicXML file to SVG pages with verovio (and PNG if inkscape is available),
to compare a conversion visually with the source PDF.

Usage: python scripts/render.py score.musicxml [outdir]
"""
import pathlib
import shutil
import subprocess
import sys

import verovio


def main():
    src = pathlib.Path(sys.argv[1])
    outdir = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else src.parent / (src.stem + "_render")
    outdir.mkdir(parents=True, exist_ok=True)
    tk = verovio.toolkit()
    tk.setOptions({"pageWidth": 2100, "pageHeight": 2970, "scale": 40})
    tk.loadFile(str(src))
    for i in range(1, tk.getPageCount() + 1):
        svg = outdir / f"page{i}.svg"
        svg.write_text(tk.renderToSVG(i))
        if shutil.which("inkscape"):
            subprocess.run(["inkscape", str(svg), "--export-type=png", "--export-width=1100",
                            "--export-background=white", "-o", str(svg.with_suffix(".png"))],
                           check=False, capture_output=True)
    print(f"{tk.getPageCount()} page(s) in {outdir}")


if __name__ == "__main__":
    main()
