"""Engrave test scores with notation programs that run here, for tests with a known answer: each program's PDF
beside its own MusicXML export of the same score (the truth, as for the other references), in tests/generated/out/
(not versioned; tests/test_scores.py makes a test class of each pair found there).

    python tests/generated/generate.py [--tools DIR] [--only NAME...]

Sources: the gap score (gaps.py: symbols the test scores lack), the jump score (jumps.py: segno, coda, D.S., endings) and the public MuseScore reference (Schütz).
Programs (tools folder, default ~/Projects/ungrave_related_software/tools): MuseScore 2.0.3 and 2.3.2 (MScore font),
3.6.2 (Leland, LelandText dynamics) AppImages from MuseScore's mirror (ftp.osuosl.org/pub/musescore/releases), and
MuseScore 4 (`mscore4portable` on the PATH) with each music font it bundles, chosen by a style file; LilyPond 2.12
(tools/lilypond-2.12.3: the tarball inside lilypond.org's installer script, extracted, never run) on gaps.ly. MuseScore 2/3
need an X display (they bundle only Qt's xcb plugin); MuseScore 4 runs with QT_QPA_PLATFORM=offscreen.
"""
import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).parent
OUT = HERE / "out"
TOOLS = pathlib.Path.home() / "Projects/ungrave_related_software/tools"

# MuseScore 4's music fonts and the text font it pairs with each
FONTS4 = {"Leland": "Leland Text", "Bravura": "Bravura Text", "Petaluma": "Petaluma Text",
          "Finale Maestro": "Finale Maestro Text", "Finale Broadway": "Finale Broadway Text",
          "Gonville": "Gonville Text", "MuseJazz": "MuseJazz Text", "Emmentaler": "MScore Text"}

# warnings expected of every generated PDF: a MuseScore 2 PDF is read as its font's family (the first warning says so)
COMMON_WARNINGS = [r"^source: musescore, its music font read as the \w+ family$"]
# MuseScore 4 makes jumps of the marks of a MusicXML file only with this preference ("Infer text type based on content")
INFER = "[import]\nmusicXml\\importInferTextType=true\n"


def programs(tools):
    """name -> (command, environment changes, style file text or None)."""
    out = {}
    for v in ("2.0.3", "2.3.2"):
        out[f"ms{v}"] = ([str(tools / f"MuseScore-{v}-x86_64.AppImage")], {}, None)
    ms3 = sorted(tools.glob("MuseScore-3.6.2*-x86_64.AppImage"))
    if ms3:
        out["ms3.6.2"] = ([str(ms3[-1])], {}, None)
    ms4 = shutil.which("mscore4portable")
    if ms4:
        for font, text in FONTS4.items():
            style = ('<?xml version="1.0" encoding="UTF-8"?>\n<museScore version="4.40"><Style>'
                     f'<musicalSymbolFont>{font}</musicalSymbolFont><musicalTextFont>{text}</musicalTextFont>'
                     '</Style></museScore>\n')
            out["ms4-" + font.replace(" ", "")] = ([ms4], {"QT_QPA_PLATFORM": "offscreen"}, style)
    return {k: v for k, v in out.items() if pathlib.Path(v[0][0]).exists()}


def run(cmd, env, style, src, dst, tmp):
    args = list(cmd)
    if style:
        mss = tmp / "font.mss"
        mss.write_text(style, encoding="utf-8")
        args += ["-S", str(mss)]
    subprocess.run(args + ["-o", str(dst), str(src)], env=dict(os.environ, **env), timeout=300,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tools", type=pathlib.Path, default=TOOLS)
    ap.add_argument("--only", nargs="*", help="program names (ms2.3.2, ms4-Bravura...)")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        sys.path.insert(0, str(HERE))
        import gaps
        import jumps
        # (gaps.xml: MuseScore 2.0 knows no .musicxml)
        sources = {"gaps": tmp / "gaps.xml", "jumps": tmp / "jumps.xml",
                   "schutz": HERE.parent / "Schütz die mit Tränen.mxl"}
        gaps.score().write("musicxml", fp=str(sources["gaps"]))
        sources["jumps"].write_text(jumps.score(), encoding="utf-8")
        config = tmp / "config"
        (config / "MuseScore").mkdir(parents=True)
        (config / "MuseScore" / "MuseScore4.ini").write_text(INFER, encoding="utf-8")
        for prog, (cmd, env, style) in programs(a.tools).items():
            if a.only and prog not in a.only:
                continue
            for name, src in sources.items():
                stem = f"{name}-{prog}"  # (no with_suffix: versions have dots)
                try:
                    for suffix in (".pdf", ".mxl"):
                        own = {"XDG_CONFIG_HOME": str(config)} if name == "jumps" and prog.startswith("ms4") else {}
                        run(cmd, dict(env, **own), style, src, OUT / (stem + suffix), tmp)
                except (subprocess.SubprocessError, OSError) as e:
                    print(f"{stem}: {e}", file=sys.stderr)
                    continue
                cfg = {"why": "generated by tests/generated/generate.py", "KNOWN_WARNINGS": COMMON_WARNINGS}
                if name == "schutz" and prog.startswith("ms2"):
                    # (MuseScore 2 leaves out a hyphen where two syllables touch, "tra" "gen" 1 pt apart: read as
                    # printed, two words, where its export has one word)
                    cfg["MAX_DIFFERING"] = 16
                (OUT / (stem + ".json")).write_text(json.dumps(cfg, indent=1), encoding="utf-8")
                print(stem)
        # old LilyPond: the gap score's .ly (no MusicXML export: test_scores.TestGeneratedLilyPond checks what it prints)
        for ly in sorted(a.tools.glob("lilypond-*/usr/bin/lilypond")):
            prog = "lilypond" + ly.parents[2].name.split("-", 1)[1]
            if a.only and prog not in a.only:
                continue
            try:
                subprocess.run([str(ly), "-o", str(OUT / f"gaps-{prog}"), str(HERE / "gaps.ly")], timeout=300,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                (OUT / f"gaps-{prog}.ps").unlink(missing_ok=True)
                print(f"gaps-{prog}")
            except (subprocess.SubprocessError, OSError) as e:  # (2.10 crashes on a current system)
                print(f"gaps-{prog}: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
