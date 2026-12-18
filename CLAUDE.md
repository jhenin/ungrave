# ungrave

Converts **vector** PDF scores to MusicXML by reading the music-font glyphs and vector paths directly (PyMuPDF). There is
deliberately **no OCR or rasterization**; that is the point of the project. One thin backend per source program: `encore`,
`musescore`, `finale`, `sibelius`, `capella`, `lilypond`, and `generic` for a font family alone.

More, loaded when working there: `src/ungrave/CLAUDE.md` (the reading rules by topic, writing MusicXML, the proof),
`src/ungrave/fonts/CLAUDE.md` (glyph tables, shapes, the glyph tool), `src/ungrave/gui/CLAUDE.md`, `web/CLAUDE.md`,
`packaging/CLAUDE.md`. `CLAUDE.local.md` (gitignored): the private test scores.

## How we work

- Commit only when the owner asks (on master, no push unless asked).
- General rules from engraving conventions, not a 100% match on the test scores; no score-specific hacks. A quirk of one PDF
  (how it was edited, annotated or put together) is no reason to add code: leave it as a known limit. If it is doubtful that
  a change is generally useful, ask the owner first (added then removed: leaving out passages painted over in white).
- In doubt about the right reading of a passage, ask the owner to judge it.
- Measure rather than assume: what a score shows on its pages beats a program's supposed habit (habits come from one or two
  scores each). Thresholds are in staff spaces (`sp`), placed in the gap between what is linked and its rivals
  (`scripts/offsets.py`).
- Never name or describe the private scores (`tests/private/`) in versioned files, this one and commit messages included.
- Never copy GPL data (MuseScore's, LilyPond's sources) into `src/ungrave/fonts/data/` (MIT; `NOTICE.md` there). The code is
  GPL-3.0-or-later.
- `README.md` is for users (the PyPI page: absolute links only), `CONTRIBUTING.md` for developers: keep both in step.

Environment: `.venv` made with uv, the package installed in editable mode (`uv sync`). Run things with `.venv/bin/python`,
`.venv/bin/ungrave-cli`; `.venv/bin/ungrave` is the window. Python 3.10 and up.

## Structure (`src/ungrave/`)

A conversion, in order (`vector.convert`); each stage hands the next the typed objects of `model.py` (declared fields, compared
by identity, copied with `replace`):

| Module | Does | Result |
|---|---|---|
| `extract.py` | `read_page`: what a page draws; the only stage knowing how a program draws a thing | `PageGraphic` |
| `layout.py` | staves, systems, the symbols of each staff, stems and barlines | `PageLayout` (`L`) |
| `apart.py` | a coda set apart on its line, moved to a system of its own before the layout | |
| `conventions.py` | how the score is drawn, measured on all pages first (`vector.survey`) | `Conventions` |
| `texts.py` | header, lyrics, figured bass, tempo, voltas (`Text.kind`) | |
| `jumps.py` | segno, coda, D.C., D.S., Fine: found before the other texts, placed by `common`, understood by `score` | `Jump`s |
| `staff.py` | one staff's notes, rests, signatures (`parse_staff`, a function per step), voices | `StaffRead` |
| `links.py` | ties and slurs, tuplets; dynamics, hairpins and words to their staff | `SystemRead` |
| `parts.py` | brackets, braces, labels, which staff is which part, hidden staves | |
| `common.py` | `build`: measures; ties over barlines, lyric alignment | `Measure`s per staff |
| `voices.py` | the voices of measures that don't add up, by a search | |
| `score.py` | `make_score`: everything in time: upbeats, spelling, slurs, hairpins, endings | `Score` |
| `musicxml.py` | `score_xml`: the only code that knows MusicXML; decides nothing musical | text |

- `vector.py` runs them (`lay_out_score`, which also brings unusual page sizes to the usual one, then `read_pages`: `survey`, then `read_page_systems` -> `read_system`; `parse_page`: one page alone, for
  tools and tests) and re-exports the names used elsewhere. Functions taking `L` unpack what they use at their start; one that
  changes a field stores it back (`L.stems = stems`).
- `graph.py`: `LinkGraph`, one per system (`SystemRead.links`): which symbol belongs to which, noted by each rule as it decides
  (a new rule should note its links). `graph.check` finds symbols of nothing, notes without their stem... without a reference.
- `profiles.py`: a font profile (`fnt` everywhere) = a font family's attributes over a program's habits (`PROFILE` of each
  backend); `BASE` documents every attribute.
- `__init__.py`: `detect()` (metadata, else `fonts.identify`, the font's content), `convert()`. A PDF whose music font is
  another family than its program's own is read with that family's font attributes; one no backend reads, by its glyphs'
  shapes (`read_by_shapes`). The first warning says so (`source: ...`).
- `cli.py`: `ungrave-cli score.pdf [-o out] [-p 1-3] [-s backend] [--proof] [--keep-breaks] [--force]`. `proof.py`: the proof.
  `glyphs.py`: `ungrave-glyphs`.
- `convert` refuses to replace a file ungrave didn't write (`ours`) unless `overwrite`/`--force`. The default output `X.mxl` is
  exactly a reference's name: in `tests/`, convert to `.musicxml` or elsewhere.

## Checking a change

1. `.venv/bin/python scripts/regress.py --save` on the code before the change; after it, without `--save`: the scores whose
   MusicXML or warnings differ (10 s; `-v` how; a name limits it). Every difference must be intended and looked at.
   `scripts/same_score.py tests/regress/base tests/regress/new`: the differences in musical terms, whatever the XML's order.
2. `.venv/bin/python -m pytest -q --quick` while editing (a score per backend); `-m pytest -q` before a commit.
3. The proof (`--proof`) or a crop of the page for what has no reference. `scripts/inspect_staff.py in.pdf PAGE SYSTEM STAFF
   [X0 X1]`: what was read there and the links. `scripts/assess.py in.pdf`: what each system's self-assessment and links object
   to. The per-measure duration check is the main self-test: almost every rhythm bug shows as `mN: duration X != Y`.

`scripts/readings.py`: the test scores as read (`model.Reading`, from `vector.read_score`), saved in `tests/readings/` and read again
by themselves when the code or the PDF changes: for any question or count over all of them (`for name, r in readings.load():`).
`offsets.py` and `assess.py` without a PDF use them.

`scripts/rescale.py [NAME] [--as-is] [-v]`: are the test scores read the same on pages 0.5 to 2.5 times as large (80 s)? A few borderline
differences are left; a new rule with a distance in points adds more (`--as-is --by 0.8 1.25` shows it best).

Other scripts: `compare.py out.musicxml ref.mxl` (note by note; not dynamics, texts or articulations), `offsets.py` (distances
of links and of their rivals), `timings.py` (seconds per stage), `profile_dump.py` (the profile a PDF is read with; diff two
after refactoring profiles), `render.py` (a MusicXML file to PNG), `screenshots.py`, and the font scripts.

A warning that disappears isn't proof: a solution may hide a misreading. Check that a conversion ran before trusting
"unchanged" (`regress.py` counts the ones not converted).

## Tests

- `tests/test_scores.py`: a class per reference score, with its `KNOWN` differences and `KNOWN_WARNINGS`, each with its reason,
  or ceilings (`MAX_...`) for a score expected to fail in places. Every `X.pdf` + `X.mxl` pair in `tests/private/` gets one,
  with attributes from `X.json`. References have export quirks: check the PDF before "fixing" a difference.
- `tests/test_jumps.py`: segno, coda, D.C..., on made-up input and the generated jump score.
- `tests/test_glyphs.py`: reading rules on made-up input, and on private scores named by `tests/private/rules.json`
  (`private_rule`); the glyph tool. `tests/test_gui.py`: the window, offscreen.
- `tests/generated/`: scores engraved here with a known answer (`gaps.py`, `jumps.py`, `generate.py`: MuseScore 2, 3 and 4 with every font,
  LilyPond 2.12; output in `out/`, gitignored). A long score is tested by an extract; the whole is in `tests/private/full/`.
- PDFs are gitignored. Tests run with `UNGRAVE_DATA=''` (no user glyph data).

Reference scores in `tests/` (KNOWN = differences of the reference, explained in the test):

| Score | Source | What it tests |
|---|---|---|
| `Schütz die mit Tränen` | MuseScore | vocal, 0 differences |
| `1.DixitDominus-RV595` | Finale | 12 staves, braced continuo, dynamics exactly as the reference |
| `Victoria` | Finale NotePad 2002, PostScript driver | lines as bundles of hairlines |
| `CS-015_Panis...` | Finale 27 with Opus fonts | early music: incipits, no meter, ranges, repeats and endings |
| `Brahms-Neue_Liebeslieder-15` | Sibelius 7.5 | the same piece in three engravings: |
| `Zum_schluss,_op.65_no.15_Brahms` | Capella | SATB and two pianos, |
| `Zum_Schluss-Wagner` | MuseScore 2 via Quartz | small piano staves; the three references disagree at places |
| `Blacking_Te_Deum` | Sibelius 2022 | hidden solo staves, labels only once: ceilings ("fail reasonably") |
| `WerrecoreOCruxTutti` | LilyPond 2.23 | ranges, musica ficta |
| `IMSLP19716...O_Magnum_Mysterium` | LilyPond 2.18 | no independent reference: the `.mxl` is our own checked output |
| `Dowland_lachrimae...` | Capella 2004 | no reference: renumbered font, read by its shapes; m24 half a measure, as printed |
| `IMSLP121417...Les_Berceaux` | Finale 2010 with Engraver fonts | no reference: an ossia in small notes (m9), elisions and tempo note in its fonts, a voice passing to the other staff (m20) |
| `1918wewillrememberthem` | Capella | no reference: no metadata, backend found by the font |

## Known limits

- Not read: ottava lines, chord symbols, ligature brackets, figures above the staff, slurs from one
  staff to another (warning), a rest printed once for two voices, tuplets whose number is printed only on the first group,
  accents drawn as shapes over a text, a lone "3" as time signature or a signature in mid-measure (warnings).
- A book of parts (each from measure 1) is read as one part. The instruments of a drum set's lines aren't named.
- MuseScore's SMuFL brace glyphs join systems but make no braced part. Header texts other than title, subtitle, composer,
  lyricist and arranger aren't written. `<sound tempo>` values that aren't printed can't be recovered.
- Encore has no reference score (checked on the proof).
