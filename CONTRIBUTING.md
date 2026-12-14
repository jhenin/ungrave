# Contributing to ungrave

## Setup

```sh
git clone https://github.com/jhenin/ungrave
cd ungrave
uv sync                    # .venv with ungrave (editable) and pytest
```

Or with pip (25.1 or later for `--group`):

```sh
pip install -e .
pip install --group dev     # pytest
```

From the source tree, `python -m ungrave` opens the window and `python -m ungrave.cli score.pdf` runs the
converter (installed: `ungrave`, `ungrave-cli`).

## Releasing

1. Tag and push: `git tag vX.Y.Z && git push origin master vX.Y.Z`. The tag is the version: setuptools-scm writes it
   to `src/ungrave/_version.py` (not versioned) when the package is built or installed; between tags it is
   `X.Y.(Z+1).devN+gHASH`. The workflow checks that the apps and the package carry the tag's version.
2. The `build` workflow (`.github/workflows/build.yml`) builds the apps with PyInstaller on Windows, macOS (Apple
   Silicon and Intel) and Linux, tests each (a conversion with its proof, the window's conversion process, the
   window opening), makes the Windows installer (Inno Setup), the disk images and the AppImage, attaches them to a
   GitHub Release, and publishes the package to PyPI (trusted publishing: environment `pypi`).
3. Its `web` job builds the site (the download page `docs/` and the web app at `app/`, see below), checks that the
   web app's conversions are the native ones, and its `pages` job publishes it to GitHub Pages (source: "GitHub
   Actions" in the repository's settings).

The apps' file names carry no version (`ungrave-windows.exe`, `ungrave-macos-arm64.dmg`, `ungrave-macos-intel.dmg`,
`ungrave-linux.AppImage`), so that the download page (`docs/index.html`, published by the workflow) links to
`releases/latest/download/<name>` and needn't change. Run the workflow by hand (Actions > build > Run workflow) to
try the builds without releasing: the files are then the run's artifacts.

To build the app of your own system (`packaging/`):

```sh
uv run --with pyinstaller --with pillow pyinstaller packaging/ungrave.spec --noconfirm   # dist/ungrave/
packaging/appimage.sh dist/ungrave ungrave-linux.AppImage path/to/appimagetool      # Linux
```

The app is two programs in one folder: `ungrave` (the window) and `ungrave-cli` (the command line, and the window's
conversion process: `ungrave-cli --worker JSON`, since a Windows window program has no standard output).
`ungrave --smoke` opens the window and closes it (a packaging test).

### The web app (`web/`)

ungrave itself, unchanged, run in the browser by [Pyodide](https://pyodide.org) (CPython in WebAssembly) in a Web
Worker, with PyMuPDF's WebAssembly wheel (PyPI); the proof is `proof.py`'s, verovio's JavaScript toolkit
standing in for its Python module (`verovio_shim.py`). `index.html` (the page), `worker.js` (loading, conversion),
`app.py` (the Python side), `sw.js` (a service worker: later visits and offline use from the cache),
`build_site.py` (the site: `docs/` at the root, the app at `app/`; the pinned versions of Pyodide, PyMuPDF, verovio
and the wheels, from jsDelivr and PyPI, in `app/config.json`; only ungrave's wheel is served by the site). PyMuPDF's wheel must match Pyodide's ABI (Pyodide 0.29: CPython 3.13,
`pyemscripten_2025_0`): change them together.

```sh
python web/build_site.py --out /tmp/site                 # builds ungrave's wheel from this checkout
python web/spike/serve.py 8000 --root /tmp/site          # then open http://127.0.0.1:8000/app/
web/test_app.sh /tmp/site /tmp/browser Victoria          # tests/Victoria.pdf in headless Firefox
python web/native_ref.py /tmp/native Victoria && python web/spike/same.py /tmp/native /tmp/browser
```

`web/spike/` holds the feasibility test and its measurements (`REPORT.md`).

## Helper scripts

- `ungrave-cli score.pdf --proof` (a user option, but the first thing to look at): `score.proof.pdf` shows each
  source page with the warnings marked, next to the result rendered by verovio.
- `python scripts/render.py out.musicxml`: renders the result to SVG/PNG pages with verovio
  (PNG needs inkscape).
- `python scripts/inspect_staff.py score.pdf PAGE SYSTEM STAFF [X0 X1]`: shows what the converter
  reads on one staff (chords with their voices, rests, beams, and glyphs left over).
- `python scripts/offsets.py [score.pdf ...] [--csv rows.csv]`: offsets of each kind of link the reader made (stem,
  flag, beam, dot, accidental, articulation) and of the nearest candidate it rejected, as histograms in staff spaces
  per program: whether a distance threshold has room, and where.
- `python scripts/rescale.py [name] [--by 0.5 2.5] [--as-is] [-v]`: converts the test scores on smaller and larger pages and compares the
  results: a difference shows a distance that should be in staff spaces, or a decision hanging by a thread.
  `--as-is` switches off the rescaling of unusual sizes the converter itself does.
- `python scripts/readings.py [name]`: saves what the converter reads of the test scores in `tests/readings/` (not versioned), and
  counts it; `readings.load()` gives it to other scripts in seconds, up to date with the code. `offsets.py` and `assess.py`
  use it when no PDF is given.
- `python scripts/compare.py out.musicxml ref.mxl [--no-lyrics]`: compares the result note by note with a
  reference MusicXML or `.mxl` file (for example the one the PDF was exported from); `--no-lyrics` for a
  reference exported without its lyrics.
- `python scripts/same_score.py a.musicxml b.musicxml` (or two folders): whether two MusicXML files say the same, whatever
  the order of their elements; for changes to the writer, on `regress.py`'s folders `tests/regress/base` and `new`
- `ungrave-glyphs score.pdf [--sheet s.pdf] [--write] [--wizard]` (also `python scripts/glyphs.py`): the fonts
  of a PDF and the characters ungrave doesn't read, with guesses; see "Adding glyphs or a font" below.
- `python scripts/profile_dump.py score.pdf -o DIR`: the profile a PDF is read with, as behaviour: diff two
  dumps to check that a change of the tables or profiles reads every PDF the same.
- `python scripts/harvest_shapes.py tests/*.pdf tests/private/*.pdf`: records the shapes of every character the
  tables read in those PDFs into `src/ungrave/fonts/data/<family>.shapes.json` (shipped: see `fonts/shapes.py`).
  Run it again after adding a test score or a family; delete those files first to rebuild them from scratch.
- `python scripts/promote_user_data.py [--from FOLDER] [--apply] [--wrong FAMILY:CHARS ...]`: what a user's glyph
  data folder (yours by default, or one sent with an issue) adds to the packaged tables and shapes; `--apply`
  writes the new entries into `src/ungrave/fonts/data` (marked "(U)"), then removes from the folder what is now
  packaged. Differing entries (overrides) are listed only; `--wrong` drops shapes learned under the wrong family.

## Testing

```sh
python -m pytest -q --quick      # while editing (seconds): one score per backend, the tests that convert little
python -m pytest -q              # before a commit: every test, in parallel (-n0: in one process, for debugging)
python scripts/regress.py --save # before changing how scores are read: the output of every test PDF, saved
python scripts/regress.py        # after it: the scores whose output or warnings changed (-v: how)
```

Without pytest, `python -m unittest discover tests` runs every test, one after the other.

Each test converts a PDF in `tests/` and compares the result with the MusicXML file the PDF was
exported from: every measure must match, apart from listed known differences (each with its
reason; most are quirks of the reference export), and the warnings must be the expected ones.
Fermatas, text lines, staff groups and the title are checked too. A test is skipped when its PDF
is absent. Every `X.pdf` + `X.mxl` pair in `tests/private/` (not versioned) gets a test too; an
optional `X.json` beside it sets that test's attributes (`BACKEND`, `KNOWN` as `[part, measure]`
pairs, `KNOWN_WARNINGS`...), with the reasons in a `"why"` entry. A private PDF whose `X.json` has
`"DIAGNOSIS": {"step": ..., "family": ...}` is checked by `tests/test_glyphs.py` instead (no reference
needed: such PDFs are there to test the glyph tool, some can't be converted).

| reference score | backend | staves | measures |
|-----------------|---------|--------|----------|
| Schütz, *Die mit Tränen säen werden* | MuseScore 4.7 | SSATB | 107 |
| Vivaldi, *Dixit Dominus* RV 595, I | Finale 27 | 11 parts on 12 staves | 58 |
| Brahms, *Neue Liebeslieder* op. 65 no. 15 | Sibelius 7.5 | SATB + piano four hands | 26 |
| the same piece, *Zum Schluss* | Capella | SATB + piano four hands | 26 |
| Blacking, *Te Deum* | Sibelius 2022 | 7 parts, solo staves hidden | 195 |
| Grudencz, *Panis evus typicatus* | Finale 27 (Opus fonts) | 5 voices, unmetered, incipits | 46 |
| Victoria, *O magnum mysterium* | Finale NotePad 2002 | SATB | 74 |
| the same piece, another edition | LilyPond 2.18 | SATB, incipits, musica ficta | 74 |

The Encore backend has no freely distributable reference score yet. The LilyPond score has no
independent reference: its `.mxl` is ungrave's own output, checked by eye against the PDF (a
regression snapshot).

Prefer general rules (engraving conventions) to a perfect match on one score: a difference that
only a score-specific rule would fix goes into the test's known differences, with its reason.
After a change, check that the other scores' outputs (and warnings) are unchanged apart from the intended
difference. Habits learned from one score are hypotheses: where the score itself can tell (a convention measured
on its pages, a symbol's meaning from what its measures hold), let it.

## How it works

Each source program has its own backend, because every program draws slightly differently.

- `src/ungrave/__init__.py`: the `BACKENDS` registry, `detect()` and `convert()`.
- The reading pipeline for PDFs with vector staff lines, stems and barlines and a music font, shared by all backends.
  `vector.py` runs its stages, after measuring the score's conventions on all its pages (`conventions.py`: which texts are
  lyrics, whether stems are as thick as barlines...): `extract.py` (what a page draws: symbols, texts, lines, beams, curves), `layout.py`
  (staves, systems, stems and barlines), `texts.py` (header, lyrics, figured bass, tempo), `jumps.py` (segno, coda, D.C., D.S.),
  `staff.py` (the notes, rests and signatures of a staff, its voices), `links.py` (ties, slurs, tuplets, dynamics), `parts.py` (which staff is which
  part). `model.py` defines what they hand each other (`PageGraphic`, `SystemRead`, `StaffRead`, `Note`, `Rest`,
  `Measure`). A backend describes its
  program with a font profile (`vector.profile(...)`): glyph tables (noteheads, rests, clefs,
  accidentals...), how characters are decoded, and hooks for the program's habits (how stems and
  barlines are told apart, how voices are assigned, where dynamics sit...). `vector.BASE` (in `profiles.py`) lists
  every attribute with its default.
- `musescore.py`, `finale.py`, `sibelius.py`, `capella.py`, `lilypond.py`, `encore.py`: thin backends, each a
  profile plus `detect` and `convert`. Encore draws staff lines, stems and barlines as glyphs: `vector` reads
  their ink as lines (`LINE_GLYPHS`).
- `common.py`: what doesn't depend on the program: measure assembly, beams, tuplets, lyric
  alignment, ties, voices.
- `graph.py`: which symbol belongs to which (a stem's notes, a dot's note, a slur's ends), noted by the rules as they
  decide, and checks on it that need no reference: `scripts/assess.py` shows what they find.
- `voices.py`: the voices of measures whose durations don't add up, found by a search (other measures keep the voices
  their stems and rests tell).
- `score.py`: the measures -> the score to write, everything placed in time (voices, spelling, slurs, hairpins, upbeats).
- `musicxml.py`: writes that score, the only code that knows MusicXML (it decides nothing musical).
- `fonts/`: the music font families (glyph tables as data files, see below) and `fonts.identify`, which names
  a PDF's family from its fonts' content. A PDF no backend claims by its metadata is read with the backend of
  its font family, or by the `generic` backend (`generic.py`) for a family defined by its data file alone.
- `glyphs.py` (`ungrave-glyphs`) and `proof.py` (`--proof`): tools around the conversion, not part of it.
  `glyphs.prepare` gives a `Session` (the survey or diagnosis of a PDF, the characters to define, where the
  answers go, and the actions that write them), shared by the command line and the window.
- `gui/` (`ungrave`, the default command; Qt through PySide6, a dependency so that `uvx ungrave` opens the window):
  `app.py`
  (settings, the conversion `Job`, the glyph panel's values: no display needed), `window.py` (the window; its test
  runs on Qt's offscreen platform), `worker.py` (one conversion in a process of its own: profiles are built when
  the backends are imported, so new glyph data is only read by a new process; it also makes Cancel possible).
  The Proof tab shows the proof PDF; warnings are placed with `proof.locate`.

## Adding glyphs or a font

What a font character means is data: `src/ungrave/fonts/data/<family>.toml` (`smufl`, `maestro`, `opus`,
`capella`, `capella3regular`, `nwc2stda`; `emmentaler` holds LilyPond's glyph names), one section per role
(`[notehead]`, `[rest]`, `[clef]`...; the list, with the values each takes, is in `src/ungrave/fonts/tables.py`).
Every section reads "glyph" = what it is:

```toml
[clef]
"A" = "treble"
[symbol]            # other symbols: the value says which (dot, clef8, brace, repeat_dot...)
"." = "dot"
[blank]             # known glyphs with nothing to read (spaces, decorations): a list
chars = ["U+0020"]
```

A glyph in no section is unknown, and reported.

A file of the same name in the user's data folder (`tables.USER`: `$UNGRAVE_DATA`, else the platform's per-user
data folder) is merged over the packaged one: its entries win, and a character it defines leaves the packaged
file's other sections. A family may live there alone. The window and `ungrave-glyphs --user` write there; the
tests set `UNGRAVE_DATA` empty (no user data), so that a contributor's own answers can't change their results.

A font family can be its data file alone: a `[font]` section says which fonts it is (`names`, or recognised
by content), how the PDF encodes their characters (`encoding`: `unicode`, `symbol` for Maestro-like symbol
fonts, `glyph-names`), whose drawing habits to read its PDFs with (`program`: a backend's, or `generic`) and
a few font settings (`src/ungrave/fonts/tables.py` lists them). `smufl`, `maestro` and `capella` are defined
this way; such a family is found by `fonts.identify` with no registration, and a PDF no backend claims is
read by the `generic` backend. A family `extends`-ing another takes its tables and `[font]` settings (not its
`names`). Python is needed only for what data can't say: `opus.py` (OpusSpecial's byte map) and `emmentaler.py`
(LilyPond's ancient-notation glyphs) have their own modules, and a new kind of encoding goes in
`fonts/generic.py` (`ENCODINGS`).

`ungrave` itself points there: a PDF it can't read gets a one-line diagnosis, and a conversion that met
unknown glyphs ends with a hint.

1. `ungrave-glyphs score.pdf`: every character of the music fonts that the tables don't read
   (also reported by the conversion as `unknown glyph U+XXXX`), with the glyph name the font gives it, its
   SMuFL name and description, where it is drawn (on a staff line or space, at a stem end, left of a
   notehead...) and a guess; then the lines it would take, by file and section.
2. `--sheet s.pdf`: each of them in context, cropped from the source pages (vector), the glyph drawn over in
   red from its outline. A glyph's text box is as tall as a line of the font (a flag's covers its whole note),
   so what a glyph draws (its ink) is read from the font program embedded in the PDF (`fonts/outlines.py`,
   with fontTools); its size (in staff spaces) is shown and helps the guesses (a flag is tall and narrow, a
   notehead about a space high, a dot tiny).
3. `--write`: append them to the data file as `[todo]` entries, pre-filled with the guess:
   `"U+E566" = { role = "blank", value = "", ok = false, why = "..." }`. No character to type: check each
   on the sheet, set `role` and `value`, then `ok = true` (read from then on; `ok = false` entries are not).
   Or `--wizard`: it writes the sheet (and offers to open it), then asks for each character in turn,
   most frequent first: Enter takes the guess, a letter picks another role and a numbered menu its value (or
   `=` and any value of that role: `=16` for a longa rest, `=3/2`);
   `l` leaves the entry for later (pre-filled, `ok = false`), `b` goes back, `q` stops. Each answer is saved at
   once in its section (`[notehead]`, `[symbol]`, `[blank]`...), and `[todo]` keeps only the entries left for
   later. Completed `[todo]` entries (`ok = true`, set by hand) are moved to their sections when the wizard
   starts.
4. Convert again; `scripts/profile_dump.py` before/after shows exactly what changed in the reading.

A glyph known only by a name no table maps (LilyPond's `scripts.mordent`, shown as `<scripts.mordent>`): the
wizard lists the SMuFL glyphs with matching names and records your choice in the `[names]` section
(`emmentaler.toml` for LilyPond), then asks its role only if the tables don't read that SMuFL glyph already.

The tool also checks what is recorded against the glyphs' shapes and places: **doubts** (a rest recorded as
whole that sits on its line like a half rest, a "notehead" as tall as a flag...) are listed, and `--wizard`
asks them again first, the shape's guess as default. Font **conventions** it can measure from the ink (where a
time symbol's or digit's origin is: `TIME_SYMBOL_DY`, `TIME_DIGIT_DY`) are proposed when they differ from the
profile's, and `--write`/`--wizard` set them in the family's `[font]` section.

For a PDF no font family reads, `ungrave-glyphs` gives a diagnosis instead: rasterized (bitmap glyphs,
out of scope), which font holds the music (by geometry alone), whether the font's glyph names tell its
characters, whether it is a variant of a known layout, or an unknown font. In the last three cases `--wizard`
makes the font a family of its own: it writes `src/ungrave/fonts/data/<font>.toml` with a `[font]` section
(the font's name; the encoding and the program guessed from the font and the PDF's metadata, confirmed from a
menu; `extends` the near family, or `smufl` for glyph names), then asks for the characters. `ungrave` then
reads such PDFs with no Python added (`--write` does the same without questions, guesses marked to check).
Data files are versioned: don't name private scores in them (the tool doesn't). A font whose codes are
renumbered by the PDF printer (codes 1, 2, 3... in order of use) can only be read per PDF.

## Adding a backend

A new backend is a module that provides `detect(doc) -> bool` (given a PyMuPDF document) and
`convert(src, dst, first_page, last_page) -> list[str]` (the warnings), registered in `BACKENDS`.
For a program that draws its staves as vector lines, this is usually a profile for `vector` and
`convert = vector.convert(..., fnt=PROFILE)`.

A reference score for a new backend is a PDF together with the MusicXML exported from the same
file by the same program, named alike (`X.pdf`, `X.mxl`).

## Licenses

The code is under the GNU GPL, version 3 or later (`LICENSE`); the font data in `src/ungrave/fonts/data` is under the
MIT License (`LICENSE` in that folder). Contributions are accepted under the license of the files they change. Data
copied into that folder must come from a source whose license allows its release under MIT (not from GPL code), and
be credited in its `NOTICE.md`.

## Third-party data

`src/ungrave/fonts/data/smufl_names.json` holds the glyph names, codepoints and descriptions of
[SMuFL](https://www.w3.org/2021/03/smufl14/) (W3C Music Notation Community Group), from its
`metadata/glyphnames.json`. Its terms, and the other projects whose data the glyph tables use, are in
`src/ungrave/fonts/data/NOTICE.md`.

## Credits for the test scores

The test scores in `tests/` (except those below) come from the
[Choral Public Domain Library](https://www.cpdl.org) and are distributed under the
[CPDL license](https://www.cpdl.org/wiki/index.php/ChoralWiki:CPDL):

- Heinrich Schütz, *Die mit Tränen säen werden* (SWV 378), typeset by Oscar Smith (2019), from its
  [CPDL page](https://www.cpdl.org/wiki/index.php/Die_mit_Tr%C3%A4nen_s%C3%A4en_werden_mit_Freuden_ernten,_SWV_378_(Heinrich_Sch%C3%BCtz)).
- Antonio Vivaldi, *Dixit Dominus* RV 595, first movement, typeset by jamc.
- Johannes Brahms, *Neue Liebeslieder* op. 65 no. 15, *Zum Schluss*, in three engravings: one made
  with Sibelius, one with Capella from James Gibb editions, and one edited by Jes Wagner with MuseScore
  (`Zum_Schluss-Wagner`, www.cafe-puccini.dk, 2020, licensed on the score under Creative Commons BY-NC-ND;
  its reference exported from the edition's MuseScore source), from its
  [CPDL page](https://cpdl.org/wiki/index.php/Zum_Schlu%C3%9F,_Op._65,_No._15_(Johannes_Brahms)).
- John Blacking, *Te Deum* (1963).
- Matthias Herman Werrecoren, *O crux viride lignum*, edited by Pierre Briaud, from its
  [CPDL page](https://cpdl.org/wiki/index.php/O_crux_viride_lignum_(Matthias_Herman_Werrecoren))
  (`WerrecoreOCruxTutti`).
- Tomás Luis de Victoria, *O magnum mysterium*, edited by Miguel Astor (2002).
- Petrus Wilhelmi de Grudencz, *Panis evus typicatus – Pange exsul typicalem – Panis ecce angelorum –
  Patribus veteribus – Tantum ergo*, from the Codex Speciálník, edited by Michael Winter (2026), with
  funding from the Cavalli Research Charity.

Distributed with its composer's permission, printed on the score ("This music can be fully distributed,
duplicated, performed, and recorded, but proper acknowledgement of the composer/arranger should be made"),
with no reference MusicXML:

- Jeremy Rawson, *1918: We Will Remember Them*, words from Laurence Binyon's *For The Fallen*,
  © 2018 Jeremy Rawson, typeset with Capella (printed through PrimoPDF: no program metadata).

From [IMSLP](https://imslp.org), under the Creative Commons Attribution-NonCommercial-ShareAlike
license:

- Tomás Luis de Victoria, *O magnum mysterium*, transcribed and edited by Nancho Alvarez, typeset with
  LilyPond, from its [IMSLP page](https://imslp.org/wiki/O_magnum_mysterium_(Victoria,_Tom%C3%A1s_Luis_de))
  (the reference is ungrave's own checked output).
- John Dowland, *Lachrimae antiquae* (Lachrimae or Seaven Teares, no. 1) a 5, edited by Ulrich Alpers,
  typeset with Capella (2004), from its [IMSLP page](https://imslp.org/wiki/Lachrimae_antiquae_(Dowland,_John))
  (a test of a PDF whose music can't be read, so it has no reference MusicXML).
