import argparse
import pathlib
import sys

from . import BACKENDS, UnsupportedPDF, __version__, convert


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="ungrave",
        description="Convert a vector PDF score to MusicXML by reading its glyphs and paths (no OCR).")
    ap.add_argument("pdf", type=pathlib.Path, help="input PDF")
    ap.add_argument("-o", "--output", type=pathlib.Path,
                    help="output file: .mxl (compressed MusicXML) or .musicxml (plain); "
                         "default: input name with .mxl")
    ap.add_argument("-p", "--pages", metavar="FIRST[-LAST]",
                    help="page range to convert, 1-based (default: all)")
    ap.add_argument("-s", "--source", choices=sorted(BACKENDS),
                    help="program that produced the PDF (default: auto-detect)")
    ap.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    first = last = None
    if args.pages:
        a, _, b = args.pages.partition("-")
        first = int(a)
        last = int(b) if b else first
    out = args.output or args.pdf.with_suffix(".mxl")

    try:
        warnings = convert(str(args.pdf), str(out), first, last, source=args.source)
    except UnsupportedPDF as e:
        print(e, file=sys.stderr)
        return 2
    for w in warnings:
        print(w, file=sys.stderr)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
