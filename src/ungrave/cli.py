import argparse
import pathlib
import re
import shlex
import sys

from . import BACKENDS, UnsupportedPDF, __version__, convert


def hint_unsupported(pdf):
    """What to say when a PDF can't be read: the diagnosis of its music font (`glyphs.diagnose`), and where
    to go next."""
    cmd = f"ungrave-glyphs {shlex.quote(pdf)}"
    try:
        from .glyphs import diagnose
        d = diagnose(pdf)
    except Exception as e:  # (a hint must never hide the error itself)
        return f"hint: `{cmd}` examines its fonts ({type(e).__name__} here: {e})"
    first = d.proposal[0] if d.proposal else ''
    out = f"diagnosis: {d.step}" + (f" (music font {d.font}" + (f", like {d.family}" if d.family else '') + ")"
                                     if d.font else '') + (f": {first}" if first else '')
    if d.step == 'rasterized':
        return out
    if d.step == 'family' and d.family:
        return out
    return out + f"\ndetails: `{cmd}`; to teach ungrave its symbols: `{cmd} --wizard`"


def hint_warnings(pdf, warnings):
    """A pointer to the glyph tool when the conversion met unknown glyphs, else None."""
    kinds = {m.group(1) for w in warnings for m in [re.search(r'unknown glyph (\S+)', w)] if m}
    if not kinds:
        return None
    from . import SHAPES_SOURCE
    if warnings and warnings[0].startswith(SHAPES_SOURCE):
        return (f"hint: {len(kinds)} kind(s) of glyph matched no known shape. This PDF numbers its music font's "
                "characters its own way, so they can't be recorded by code; converting other PDFs of the same "
                "family teaches ungrave more shapes")
    cmd = f"ungrave-glyphs {shlex.quote(pdf)}"
    return (f"hint: {len(kinds)} kind(s) of unknown glyph were not read; `{cmd}` shows what they may be, "
            f"`{cmd} --wizard` records them")


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="ungrave-cli",
        description="Convert a vector PDF score to MusicXML by reading its glyphs and paths (no OCR).")
    ap.add_argument("pdf", type=pathlib.Path, help="input PDF")
    ap.add_argument("-o", "--output", type=pathlib.Path,
                    help="output file: .mxl (compressed MusicXML) or .musicxml (plain); "
                         "default: input name with .mxl")
    ap.add_argument("-p", "--pages", metavar="FIRST[-LAST]",
                    help="page range to convert, 1-based (default: all)")
    ap.add_argument("-s", "--source", choices=sorted(BACKENDS),
                    help="program that produced the PDF (default: auto-detect)")
    ap.add_argument("--proof", action="store_true",
                    help="also write NAME.proof.pdf: each source page with the warnings marked, "
                         "next to the result's rendering (laid out like the source, with or without --keep-breaks)")
    ap.add_argument("--keep-breaks", action="store_true",
                    help="keep the source's system and page breaks (default: left out, for the notation "
                         "program to lay the score out anew)")
    ap.add_argument("-f", "--force", action="store_true",
                    help="replace the output files even if they were not written by ungrave "
                         "(e.g. the MusicXML exported with the PDF)")
    ap.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    first = last = None
    if args.pages:
        a, _, b = args.pages.partition("-")
        first = int(a)
        last = int(b) if b else first
    out = args.output or args.pdf.with_suffix(".mxl")

    from .fonts import userdata
    tidied = userdata.tidy_if_changed()
    if tidied:
        print(f"your glyph data: {len(tidied)} entr{'ies' if len(tidied) > 1 else 'y'} now in ungrave's own data, "
              f"removed ({'; '.join(tidied)})", file=sys.stderr)
    try:
        proof = out.with_suffix(".proof.pdf") if args.proof else None
        warnings = convert(str(args.pdf), str(out), first, last, source=args.source,
                           breaks=args.keep_breaks, proof=proof and str(proof), overwrite=args.force)
    except UnsupportedPDF as e:
        print(e, file=sys.stderr)
        print(hint_unsupported(str(args.pdf)), file=sys.stderr)
        return 2
    except FileExistsError as e:
        print(f"{e}: choose another name with -o, or use --force", file=sys.stderr)
        return 2
    for w in warnings:
        print(w, file=sys.stderr)
    hint = hint_warnings(str(args.pdf), warnings)
    if hint:
        print(hint, file=sys.stderr)
    print(f"wrote {out}")
    if proof:
        print(f"wrote {proof}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
