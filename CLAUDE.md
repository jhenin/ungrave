# ungrave

Converts **vector** PDF scores to MusicXML by reading the music-font glyphs and vector paths
directly (PyMuPDF). There is deliberately **no OCR or rasterization**; that is the point of the
project. One backend per source program: `encore`, `musescore`, `finale`,
`sibelius`, `capella` and `lilypond` so far, and the owner wants to add other sources later.

## Layout

- `src/ungrave/__init__.py`: `BACKENDS` registry, `detect()`, `convert()` dispatch. A PDF a backend claims by its metadata whose
  music font is another family than the backend's own (`OWN_FAMILY`; MuseScore 2's MScore) is read with that family's
  font attributes over the backend's habits (`font_family`, `profile_for`; first warning `source: X, its music font
  read as the F family`). A PDF no backend claims
  (e.g. its printer driver replaced the program's name in the metadata) goes to the backend built on its music
  font family (`fonts.identify`, `FAMILY_BACKENDS`); the first warning then says so (`source: ...`).
- `src/ungrave/common.py`: program-independent parts: `build` (measure
  assembly from `StaffRead`s), beam types, tuplets, lyric DP, hairpins, `fix_ties`. Tolerances there are Encore's; functions taking
  `u` scale them (u = staff space/4).
- `src/ungrave/graph.py`: `LinkGraph`, one per system (`SystemRead.links`): which symbol belongs to which (stem, beam, flag,
  dot, accidental, articulation, tremolo, grace, tie, slur; kinds in its docstring), each `Link` noted by the rule of
  `staff.py`/`links.py` that decided it, with the distance in staff spaces and the rule's case; a rule that takes a decision
  back removes the link. The objects hold the data, the graph only refers to them (`of`, `ends`: from either end).
  `graph.check`: what is wrong with the links, without a reference (a dot, flag or articulation of nothing, a half or black
  note without its stem, a dot of two notes, two accidentals on a note, a flag and a beam on one stem). In the
  self-assessment as `'links'`, apart from its total; shown by `scripts/assess.py`. It found some 130 misreadings the total
  didn't see (a new rule should note its links: an unnoted one shows up here).
- `src/ungrave/score.py` (`make_score`): the `Measure`s of each staff -> the `Score` to write (`model.py`: `ScorePart`,
  `ScoreMeasure`, `Event`, `Mark`, `Span`), everything in time and nothing of PDF or XML: upbeats and split measures
  (`short_measures`), spelling, the voices on one timeline, slurs (`Slurs`), hairpins and dashed lines (`Lines`), endings.
- `src/ungrave/voices.py` (`repair`, after `common.voices_by_rhythm`): the voices of the measures that don't add up, by a
  search: the events from left to right, each in a voice and at a time (dynamic programming), at the least cost in broken
  conventions (stems, beams, crossing, silences without a rest, times of other staves at the same x; weights at its top). Only
  measures that fail (`unsound`, as the writer would place them), so a measure read rightly can't change. A solution is
  taken only when cheap (`LIMIT`: a dear one explains away another misreading) and when a voice fills the measure with what is
  printed; notes sound together only with heads touching; a part as overfull as others that don't fit either is left (the
  meter is wrong). On a long vocal score with piano: 55 duration warnings -> 20 (with the rules below), each changed measure
  checked on the page.
- `src/ungrave/musicxml.py` (`score_xml`): the `Score` -> MusicXML text, with ElementTree; the only code that knows the
  format (`save`, `read`, `strip_breaks` too).
- `src/ungrave/encore.py`: the Encore backend, a thin one like the others (`detect`, `PROFILE`, `convert` =
  `vector.convert`): its glyph-drawn staves, stems and barlines are read as lines from their ink (`LINE_GLYPHS`).
- `src/ungrave/model.py`: what the stages hand each other, as classes with declared fields (no dicts, no attributes added
  on the fly): `PageGraphic` (what a page draws: `Glyph`, `Text`, `HLine`, `VLine`, `Beam`, arcs), `SystemRead` (a list of
  `StaffRead`, with the system's groups, voltas, assessment), `Note`, `Rest`, `Staff`, `Measure` (from `common.build`), `Score` and its parts (from `score.make_score`).
  `replace(x, field=...)` copies. Objects compare by identity. Line tuples unpack in field order.
- The reading pipeline for PDFs with vector staff lines, stems and barlines and a music font, in stages:
  `extract.py` (`read_page`: PDF page -> `PageGraphic`; the only stage that knows how a program draws a thing: line
  glyphs, hairline bundles, curves in pieces), `layout.py` (`lay_out_staves`, `lay_out_lines` -> `PageLayout` `L`: staves, systems, the symbols of
  each staff, stems and barlines), `texts.py` (header, lyrics, figured bass, tempo, voltas: `Text.kind`), `staff.py`
  (`parse_staff`: one function per step; `layer_voices`, `cross_staff_beams`), `links.py` (ties and slurs, tuplets,
  dynamics, hairpins and words to their staff), `parts.py` (brackets, braces, labels, `assign_parts`, hidden staves).
  `vector.py` runs them (`read_pages`: `survey`, then `read_page_systems` -> `read_system`; `assess`; the generic `convert`;
  `parse_page`: one page alone, for tools and tests) and re-exports the names
  used elsewhere. Functions taking `L` unpack what they use at their start; one that changes a field stores it back
  (`L.stems = stems`).
- `src/ungrave/conventions.py`: `Conventions`, what the score's pages show of how it is drawn (bars as thin as stems, style
  and depth of the figured bass, style and row heights of the lyrics, hyphens, side of the dynamics). `vector.survey` measures
  each on every page before it is used on any, one after the other (each needs the ones before); then a page is read by
  itself, with the score's conventions. Everywhere: the page's own evidence first, the score's where the page has none, the
  profile's setting last. Pages in another music font (from another program) are a group with conventions of their own.
- `src/ungrave/profiles.py`: font profiles (`fnt` in every function above): `BASE` holds the defaults of every attribute
  (glyph tables, hooks, conventions; see the comments there), `profile(base, **changes)` makes one (also as
  `vector.BASE`, `vector.profile`).
- `src/ungrave/fonts/`: music font families (`maestro`, `opus`, `smufl`, `emmentaler`, `capella`, `sonata`), each a
  `FONT` profile holding only what follows from the font (glyph tables, `decode`, metrics, companion fonts).
  A family may be a data file alone (`[font]` section: `names`, `encoding` unicode/symbol/glyph-names,
  `program` whose habits, font settings; `fonts/generic.py`: `family_font`, `font_for`, `profile` = font
  attributes `FONT_ATTRS` over the program's `PROFILE` or `vector.BASE`): smufl, maestro and capella are (their
  modules only alias `FONT`); opus and emmentaler keep code (`fonts.CODE_PROGRAMS`). `fonts.families()` is the
  one registry (code families + `tables.data_families()`), used by `identify` and `ungrave-glyphs`.
  `fonts.identify(doc)` names the family from the fonts' content alone (no metadata): a font with noteheads
  made mostly (80%) of a family's symbols, holding a tenth of the most noteheads a font of the PDF holds (a text
  font's few 'w'/'o' letters had decided once Maestro's 'o' became a harmonic); a family named by its font beats
  content-only ones, and a family
  beats the one it `extends`. A family not in `FAMILY_BACKENDS` is read by the `generic` backend
  (`src/ungrave/generic.py`, never claims by metadata; `-s generic`). Being phased in (plan: font-first detection; for now it runs
  beside `detect` and agrees with it on every test score).
- Licences: the code is GPL-3.0-or-later (`LICENSE`), the font data MIT (`src/ungrave/fonts/data/LICENSE`; sources
  credited in `NOTICE.md` there): never copy GPL data (e.g. from MuseScore or LilyPond sources) into that folder.
- Glyph tables are data: `src/ungrave/fonts/data/<family>.toml` (sections = roles, keys = decoded characters,
  "U+XXXX" for invisible ones; every section is "glyph" = meaning, `[symbol]` included: other symbols, the value
  says which, e.g. `"." = "dot"`), loaded by `fonts/tables.py` (`ROLES`/`SYMBOLS` registry, `load`, `known`,
  `role_of`; `extends` merges a family over another, a one-glyph symbol (dot, met_dot, clef8, time_plus) replacing
  the parent's; `[todo]` entries count only with `ok = true`).
  Entries not seen in a test score come from other projects' font data (MIT; `fonts/data/NOTICE.md`, marked in
  the files): Finale 27's legacy-font conversion data as published by openmusx/smufl-mapping (`maestro.toml`'s (F),
  authoritative for the Maestro layout: it showed the old double sharp/flat 0x86/0xBC and the 0xE5/0xF4 "flags"
  wrong) and copyist's tables (capella's WIMA layout = ungrave's keys read as Mac Roman; `mscore.toml`: MuseScore 1/
  MuseScore 2's MScore at U+E100..., feta order; LilyPond names). `scripts/import_legacy_map.py` makes a family from
  such a mapping (`engraver.toml`: Maestro with [unset] for the codes Engraver draws otherwise); `scripts/coverage.py`
  lists the entries no test PDF uses and `--probe X.pdf` what a candidate PDF adds (gaps: `tests/private/GAPS.md`).
  A family `extends`-ing another may list the parent's characters it doesn't read in `[unset] chars`.
  `scripts/check_legacy.py` checks a legacy font's mapping against the fonts (MakeMusic's installer MMFonts.msi,
  extracted with 7z in `~/Projects/ungrave_related_software/fonts/`, never committed): each mapped byte's glyph beside
  its SMuFL successor's (Finale Maestro/Engraver/Jazz/Broadway/Legacy redraw the legacy designs: the verdicts flag,
  `--sheet` draws them for the eye), and `--entries-sheet --beside` draws every entry of a family in its font and in
  its parent's: an inherited entry holds only where both draw the same symbol (it found 13 in engraver.toml, and
  Maestro's 0x6D, a short trill, not the letter m: OpusText's m is mapped to SMuFL's dynamic m). Families from Finale's
  data: engraver, jazz, broadwaycopyist (extend maestro; Petrucci draws Maestro's symbols and is read as maestro).
  `scripts/harvest_shapes.py --font F.ttf --family X` makes shape signatures from a font file (identical to those
  harvested from a PDF embedding it). `shapes.recognise` tries parent families first: a family extending another must
  match more than it, and inherits only the shapes of characters it reads. `extends` keeps a parent's character in its other sections: a child
  family can't take a meaning away (capella3regular reads capella's bytes as Latin-1, capella as Mac Roman).
  `[font]` is not merged through `extends` by `raw` (`font_section` inherits it, minus `names`); `tables.clear()`
  empties every cache built on the files. User data: `tables.USER` (`$UNGRAVE_DATA`, '' = none; else the
  platform's per-user data folder `.../ungrave/fonts`): a file there is merged over the packaged one by `own`
  (`overlay`: user entries win, a character it defines leaves the packaged file's other sections, one-glyph
  symbols replaced, [blank] joined), or is a family alone (`exists`, `data_families` see both, `user_path`).
  `fonts/userdata.py`: entries and shapes the packaged data holds alike leave the user's files (`tidy_if_changed`,
  once per change of the packaged data: its fingerprint in `USER/.packaged`; called by `convert`, `cli.main`,
  `ungrave-glyphs`; never in `convert`'s warnings). An entry counts only as its character's single meaning (a user
  entry also takes the character out of the packaged file's other sections); an override stays.
  `scripts/promote_user_data.py` adds a user folder's new entries to the packaged data ("(U)" in the tables).
  Tests set `UNGRAVE_DATA=''`; `$UNGRAVE_TABLES` replaces the packaged folder (`DATA`) in a process (GUI test).
  `ungrave.profile_for` rebuilds a data-family backend's font attributes from the current tables over its
  `PROFILE` (built at import): the GUI surveys in its own process after writing answers. `glyphs.prepare` -> `Session` (survey/diagnosis, `todo()`, `record`/`later`/`name`/
  `write_font`/`write_conventions`): `main` prints around it (`--user` writes to the user folder).
  `fonts/data/smufl_names.json`: every SMuFL name/codepoint/description. `fonts/outlines.py`: what a glyph draws (its
  ink), from the embedded font program (TrueType glyf, CFF; fontTools) placed by `page.get_texttrace()` (glyph
  ids): text boxes are line-height tall, so a flag's box covers its note. Tool only (`ungrave-glyphs`: `Occ.ink`,
  shape hints `small`/`head-sized`/`tall`/`hollow` (two contours)/`hangs`/`sits` (flat rest on a line), value
  guesses (black/half heads, whole/half rests), glyphs drawn in red on the context sheet; `glyphs.conventions`
  measures font settings from the ink (`CONVENTIONS`: TIME_SYMBOL_DY, TIME_DIGIT_DY), written to [font] by
  `--write`/`--wizard`; `glyphs.doubts`: recorded meanings the shapes contradict, asked again by the wizard).
  Two embedded fonts may share a name (subsets): `_traced` picks a character's by its glyph's advance width; font
  programs are cached on the document (`doc._ungrave_programs`: an `id()` is reused by later documents).
  `fonts/shapes.py`: characters recognised by their glyphs' shapes, used by the conversion: a *signature* (ink box in
  em around the origin + 16x16 grid, not the outline; `same`: boxes within 0.01 em, grids within 6%), a library per
  family (`data/<family>.shapes.json` shipped beside its tables, harvested by `scripts/harvest_shapes.py`;
  `<family>.shapes.json` in the user folder, learned after each conversion by `ungrave.learn_shapes` under `fonts.identify`'s family, only
  from fonts whose characters are 80% read in the document; a new family taught by the wizard gets its file at its
  first conversion). When no backend reads a PDF (UnsupportedPDF, not with `-s`), `ungrave.read_by_shapes`:
  `shapes.recognise` decodes each font whose occurrences the family matches at least half (a notehead among them;
  a family's shapes include those of the family it `extends`; equally near characters: the role first in table
  order, `nearest`), composed over the profile's decode (`compose`); first warning `SHAPES_SOURCE`, and its
  unknown glyphs are not offered for teaching (cli hint, GUI worker). Glyph names no table
  maps (`<name>`): `names.smufl_candidates` (SMuFL names with the same words, common notation first) gives the
  guess, and the wizard records the chosen glyph in `[names]` (`set_name`: emmentaler.toml for LilyPond, else
  the family's file), then asks the role only if the profile doesn't read it. `fonts/names.py`: glyph names in a
  PDF (/Differences, embedded programs via fontTools) and their meaning (SMuFL, Emmentaler, `make_decode`).
- `src/ungrave/glyphs.py` (command `ungrave-glyphs` = `glyphs.main`; `scripts/glyphs.py` wraps it):
  development tool, not used by conversion: `survey` (every font character, role or UNKNOWN, name, geometry
  hints, guess), `snippet`, `context_sheet` (vector crops, numbered rows), `write_todo` (pre-filled `[todo]`
  entries), `set_todo`, `set_entry` (a confirmed answer into its section; [todo] and its legend go once empty),
  `settle` (completed [todo] entries to their sections), `wizard` (asks role/value per character, answers
  written by `set_entry`, `ask`/`say` injectable for tests), `font_guess`/`ask_font`/
  `set_font` (the wizard first makes an unread font a data family: [font] + its spaces as [blank]; headers
  never name the PDF), `defined` (characters already answered are skipped),
  `diagnose` (strategy for an unread font: rasterized / family / names / near / new-family / reencoded).
  `cli.py` prints `hint_unsupported` (the diagnosis) on UnsupportedPDF and `hint_warnings` after unknown
  glyphs (CLI only: `convert`'s messages and warnings are unchanged). Tests: `tests/test_glyphs.py`; private PDFs get a
  diagnosis test from `"DIAGNOSIS"` in their `X.json`.
- `src/ungrave/musescore.py`, `finale.py`, `sibelius.py`, `capella.py`, `lilypond.py`: thin backends: a font
  family's `FONT` plus the program's habits (`PROFILE`), `detect`, `convert` (= `vector.convert`). The
  habits come from one or two scores each: hypotheses, to be measured on the score where possible.
- Boundary: `vector` and its stages read PDFs into `SystemRead`s; `common` builds `Measure`s, `score` the `Score`, `musicxml` the file.
- `src/ungrave/cli.py`: `ungrave-cli score.pdf [-o out] [-p 1-3] [-s <backend>]`; `ungrave-glyphs` (glyphs.py).
  `ungrave` (no suffix) is the window (`gui.app.main`; `python -m ungrave`): options given to it get a pointer to
  `ungrave-cli`. PySide6-Essentials is a regular dependency, so that `uvx ungrave` opens the window with nothing
  installed.
- Distribution: `packaging/` (PyInstaller `ungrave.spec`: two programs in one folder, the window `ungrave` and the
  console `ungrave-cli`, which in the frozen app also runs the window's worker (`--worker JSON`,
  `gui.app.worker_command`: a Windows window program has no stdout); PyMuPDF's layout left
  out; on Linux every X11 library of Qt's xcb plugin must be bundled, `check_x11.sh`: a bundled libxkbcommon with the
  system's libxkbcommon-x11 is the likely crash of issue #1; `ungrave.iss` Inno Setup per-user installer with "Open with" for PDFs; `appimage.sh`; icon from
  `gui/icon.svg`). `.github/workflows/build.yml`: on a `v*` tag (or by hand) builds and smoke-tests the apps on
  Windows, macOS arm64/Intel and Linux (ubuntu-22.04), releases them under unversioned names
  (`releases/latest/download/ungrave-windows.exe`...), and publishes to PyPI (trusted publishing). The version is the git tag (setuptools-scm -> `_version.py`, not
  versioned; checked against the tag in the workflow); `MANIFEST.in` keeps the test scores out of the sdist. `docs/index.html`
  is the download page (OS detection, first-launch steps for the unsigned apps;
  screenshots of the window made by `scripts/screenshots.py`, offscreen, from two CPDL test scores).
  `ungrave --smoke` opens and closes the window; the macOS file-open event is handled in `gui.app.main`.
- `web/`: the web app, ungrave unchanged in the browser (Pyodide 0.29 = CPython 3.13 in a Web Worker, PyMuPDF's
  `pyemscripten_2025_0` wasm wheel from PyPI; nothing in `src/` knows about it). `index.html` (page; proof
  pages rendered when scrolled to), `worker.js`, `app.py` (Python side: `convert` with proof, `page_png`, hints worded
  for the browser), `verovio_shim.py` (a `verovio` module over verovio's JS toolkit: `proof.py` runs as is), `sw.js`
  (service worker, cache), `build_site.py` (the Pages site: `docs/` at the root, the app at `app/`, pinned asset URLs in
  `app/config.json`: jsDelivr and PyPI; only ungrave's wheel on the site). The workflow's `web` job builds it and checks, in headless Firefox (`test_app.sh`, `web/spike/serve.py`),
  that the app's MusicXML equals the native one (`native_ref.py`, `web/spike/same.py`); `pages` deploys it on a tag
  (Pages source: GitHub Actions). No user data in the browser (`UNGRAVE_DATA=''`): glyph teaching stays in the desktop
  app. `web/spike/`: the feasibility test (`REPORT.md`: sizes, times).
- `src/ungrave/gui/` (`ungrave`, Qt via PySide6-Essentials, a dependency;
  Tk was dropped: uv's python-build-standalone Tk has no Xft, so its text is not anti-aliased on Linux): `app.py` (settings in `gui.json` beside the
  user data, `Job` = `worker.py` run as `python -m ungrave.gui.worker` in a new process: backend profiles are built
  at import, so glyph answers are read only by a fresh process; value menus/parsing of the glyph panel),
  `updates.py` (opt-in check for a new version, no Qt: GitHub's latest release at most once a day, in a thread polled
  by the window's QTimer; asked once on the second launch through the info bar, `gui.json` keys `launches`,
  `update_check`, `update_last`, `update_latest`; a newer release is a header link, never the info bar; the About menu
  turns it on/off; a dev build never checks; how to update: the download page for the frozen app, else pip / uv tool /
  uvx; the web app needs none: `sw.js` fetches its files network-first and `config.json` names the versioned wheel),
  `window.py` (a header of two rows: the workflow (open, file, open in notation program, Save MusicXML) over the
  conversion's options (pages, source, keep breaks, Convert again, Glyphs...); an info bar (`guide`) for what needs
  fixing; an empty drop page until a PDF is opened; tabs Proof = the proof PDF page by page + warnings located by
  `proof.locate`, then the fix tabs, hidden until needed (`fix_tabs`; fixes should stay less prominent than
  convert -> check -> save): Unknown characters = `glyphs.prepare(..., user=True)` Session with crops from
  `context_sheet`, Diagnosis; pages and crops rendered at the screen's device pixel ratio). Background work is polled by a QTimer (Job's queue, the survey thread's
  queue), not Qt signals. `tests/test_gui.py` (the window test runs with QT_QPA_PLATFORM=offscreen).
- `README.md` is for users (it is the PyPI page: absolute links only); `CONTRIBUTING.md` for developers
  (setup, scripts, tests, architecture, adding a backend, test-score credits).
- `src/ungrave/proof.py`: `--proof` PDF: each source page with the warnings marked (located through
  `Log.geometry`: system boxes, measure boxes by (part name, measure number); warning texts are parsed for
  `pN sM [NAME mK]:` and `xN`/`arc A-B`), next to verovio's rendering (SVG -> PDF by MuPDF, with two
  SVG fixes, see its docstring). Rendered pages are paired with source pages by their first measure
  (`measure@n` in the SVG), not by position: a title page has no music. Hidden staves: verovio ignores
  per-staff visibility (MusicXML `staff-details`, MEI `staffDef@visible`) but hides empty staves in a
  score marked `optimize` in MEI; a score that hides staves (`geometry['hides_staves']`) is rendered
  both ways and each page takes the rendering whose staff count is nearest the original's. Verovio's
  default `condense: auto` must be turned off for the other rendering. Pages get the source page's shape
  (`justifyVertically` spreads systems and staves), or the tallest content's height if larger (a fixed page
  height cuts content off; verovio has one page height for all pages, so a page needing less, whose systems
  can't be spread that far, is then cut to its content, but not below the source's shape). MuPDF ignores verovio's CSS: polylines (hairpins) need a stroke colour and the
  `placeholder` groups (one dot each) are dropped. Warning prefixes `pN sM`
  (page and system, both from 1) are part of this interface: keep them.
- Breaks: `musicxml` writes the source's system/page breaks (`<print new-system/new-page>`), so the
  rendering follows the source pages; the CLI and the window strip them (`musicxml.strip_breaks`) unless `--keep-breaks`
  / "Keep breaks" (off by default; `convert(breaks=True)` keeps them, the API default) after the proof is made, so
  the proof always follows the source's pages. A break may share its `<print>` with a hidden staff.
- Hidden staves: a part left out of a system (filler measures, `box` None) gets `<staff-details
  print-object="no">` there and `"yes"` when it returns (`ScoreMeasure.hidden`). MuseScore honours it; verovio doesn't (see proof.py). Page margins
  come from what the reading keeps of the pages with music, all of them (`layout.kept_extent`, per page in
  `read_page_systems`' info, joined in `convert`): staves, music glyphs, written texts (`KEPT_TEXTS`), arcs and the
  verticals at the staves; not footers, page numbers, measure numbers, images or a printer's crop and registration
  marks (they had made zero side margins).
- `scripts/render.py`: verovio render of a MusicXML file to SVG/PNG pages (needs inkscape for PNG).
- `scripts/inspect_staff.py`: dumps chords (with voices, and what each note is linked to), rests, leftover glyphs and beams for one staff
  (any backend).
- `scripts/regress.py`: the output of every test PDF against a saved baseline (below, Tests).
- `scripts/timings.py`: seconds per stage of a conversion (see Speed, below).
- `scripts/assess.py`: the self-assessment of each system of a conversion (below), with the places it objects to.
- `scripts/offsets.py`: how far apart linked elements are (head-stem, flag, beam, dot, accidental, articulation), for
  the links `parse_page` made and for the nearest rival, per backend over the reference PDFs (histograms in sp,
  `--csv`): where a threshold has room. The links are the graph's; the rivals are looked for (beams in a second
  `read_page`: compare its objects by geometry).
- `scripts/glyphs.py`: = `ungrave-glyphs`, see `glyphs.py` above (`--sheet`, `--write`, `--wizard`, `--diagnose`).
- `scripts/profile_dump.py`: the profile each PDF is read with, as behaviour (tables, `decode` of every
  character used, spans `text_filter` drops, hooks by name): diff two dumps to check a refactoring of profiles.
- `scripts/compare.py`: note-by-note comparison of a conversion with a reference MusicXML/.mxl (a measure's
  voices in a canonical order, since voice numbers are the program's choice; hidden rests skipped;
  `ignore=` known differing (part, measure) pairs or (part, 'slurs')).
- Tests, three levels (`tests/conftest.py`): `.venv/bin/python -m pytest -q --quick` while editing (2 s: a score per backend,
  `QUICK_SCORES`, and the tests that convert little); `-m pytest -q` before a commit (all, 13 s in 8 processes with
  pytest-xdist; `-n0` for one process; `-m unittest discover tests` also works); `scripts/regress.py` after a change to the
  reading (7 s: `--save` on the code before it, then without: the scores whose MusicXML or warnings differ, `-v` how;
  files in `tests/regress/`, gitignored). A class with a `setUpClass` stays in one process (`xdist_group`). A long
  score is tested by an extract of a few pages (the whole PDF in `tests/private/full/`, which no test reads).
- `tests/test_scores.py`. One class
  per reference score (`Base` subclass, with `KNOWN` differences and `KNOWN_WARNINGS`, each with its
  reason, or ceilings for a score expected to fail in places); every `X.pdf` + `X.mxl` pair in
  `tests/private/` gets one automatically, with its attributes from an optional `X.json` beside it (`KNOWN`
  as `[part, measure]` pairs, `KNOWN_WARNINGS`, `BACKEND`; reasons in `"why"`). A reference must have the
  PDF's name (`X.pdf`, `X.mxl`).
- `tests/private/`: the owner's private test scores (gitignored); `rules.json` there names the scores checking one
  reading rule each (`test_glyphs.private_rule`). Don't name or describe them in versioned
  files (this one included); notes about them go in `CLAUDE.local.md`.
- `tests/generated/`: scores engraved here with a known answer. `gaps.py` writes the gap score (symbols the test
  scores lacked: double accidentals, x/diamond heads, fff/ppp/sfz/fp, mordent/turn/trill, 8va/8vb clefs, 16th-64th,
  grace note, segno/coda); `generate.py` engraves it and the Schütz reference with MuseScore 2.0.3/2.3.2/3.6.2
  (AppImages from MuseScore's mirror, in `~/Projects/ungrave_related_software/tools`; they need an X display) and
  MuseScore 4 with each bundled music font (a style file), into `tests/generated/out/` (gitignored): each PDF beside
  that program's own MusicXML export and an `X.json`. `test_scores.py` makes a `TestGenerated_*` class of each pair
  (none when `out/` is absent). Segno and coda are expected unknown glyphs (not read yet). LilyPond 2.12 (the tarball
  in lilypond.org's installer script, extracted) engraves `gaps.ly`; no MusicXML export: `TestGeneratedLilyPond`
  checks what it prints. LilyPond 2.12 sets dynamics as letters of `feta-alphabet<size>` (`emmentaler.ALPHABET`).

Environment: `.venv` made with uv, package installed in editable mode (`uv sync`; verovio is a regular dependency).
Run things with `.venv/bin/python`, `.venv/bin/ungrave-cli` (`.venv/bin/ungrave` is the window).

## Reference scores and verification loop

Vector backends: each PDF in `tests/` and `tests/private/` with the `.mxl` it was exported from. The
PDFs are gitignored (`*.pdf`). For each, the expected warnings are only the `header:` line (plus the test's
`KNOWN_WARNINGS`), and `scripts/compare.py out.musicxml ref.mxl` must report 0 measures differing apart
from the test's `KNOWN` ones (the unit test checks both, plus fermatas, text lines, staff groups and the
title). References have export quirks: check the PDF before "fixing" a difference, and compare with
another engraving of the same piece when there is one.
- `Schütz die mit Tränen` (MuseScore): SSATB, 6 pages, 107 measures (0/535).
- `1.DixitDominus-RV595` (Finale, CPDL): 11 parts on 12 staves (B.C. braced), 19 pages, 58 measures
  (16/696, all `KNOWN`: the reference's lyric syllable types contradict the printed hyphens in m35/48/49;
  Oboe m51-53 are two whole notes in two voices, printed exactly like a chord). Its dynamics, texts,
  fermatas and dynamic placements also match the reference exactly.
- `Brahms-Neue_Liebeslieder-15` (Sibelius 7.5, CPDL): SATB + two pianos (2 braced staves each, several
  voices), 6 pages, 26 measures (27/208 measures + slurs of 3 parts, all `KNOWN` reference quirks: hyphens
  kept as lyric text, an invisible 6/4 in m26, ties encoded as slurs and the reverse, no slurs on the
  pianos' lower staves).
- `Zum_schluss,_op.65_no.15_Brahms` (Capella, CPDL): the same piece (49/208 measures + slurs of Piano I,
  all `KNOWN`: the reference keeps typed hyphens as text, ties whole chords, splits voices
  its own way).

- `Zum_Schluss-Wagner` (MuseScore through macOS Quartz, CPDL, ed. Jes Wagner; reference exported from its MuseScore
  source): the same piece again, 208 measures (7 `KNOWN`: source quirks, among
  them voices numbered otherwise). Two voices in unison side by side: the stem-down head right after the stem-up
  one, within half a space (MuseScore's gap: 0.3 sp; the reverse order is one voice's consecutive notes). MuseScore 2's MScore font;
  the pianos on small staves (0.7) on the same pages as the voices: line widths (stems vs barlines) and the normal
  notehead size are measured per staff on a page with several staff sizes (they were per page: no vocal stems, 102
  piano heads taken for grace notes), and a key signature's first sign may stand 2 spaces of the system's largest
  staff after a smaller staff's clef (MuseScore aligns signatures across the system). A label naming several parts
  (both pianos "Pno.") identifies none: clef and range decide. A dashed line ending just past the system's closing
  barline (within a staff space) ends in its last measure.

- `Blacking_Te_Deum` (Sibelius 2022, CPDL): 7 parts (3 solo staves, mostly hidden), 25 pages, 195
  measures; staff labels only in the first system. A "fail reasonably" score: the solo staves can't be
  told from the tutti ones, so the test has ceilings (`MAX_DIFFERING`, `MAX_WARNINGS`) instead of KNOWN.

- `CS-015_Panis_ecce_panis_ewus_etc-v1` (Finale 27 with Sibelius's Opus fonts, via iLovePDF, CPDL): an early-music
  edition, 5 voices, 4 pages, 46 measures (5/230, all `KNOWN`: the reference has each voice's range, two small
  notes before the first note, as a chord in m1). Its export has no lyrics and no fermatas (`LYRICS`,
  `FERMATAS = False`). Read with the Opus profile (detected as `sibelius`: no program metadata).

- `Dowland_lachrimae_antiquae_Flow_my_tears_a_5` (Capella 2004, Windows PostScript driver + Ghostscript 7):
  no reference. Its music font is re-encoded (codes 1, 2, ... in order of use; the TrueType subset keeps
  Capella's glyph numbers and outlines), so no code is recognised: it is read by its glyphs' shapes
  (`fonts.shapes`) as capella3regular, all 18 of its characters (5 parts, 25 measures, 470 notes; checked on the
  proof). Three were identified by their glyph numbers (which follow the codes: A = 20, I = 28): "2", the older font's
  "H" (an 8 of its own under a clef, kept as shapes of "þ"; unread, two parts were an octave too high) and a black diamond
  (the voices' ranges). Its cut C is drawn over a 4/2 covered in white: a time symbol over digits is one signature, the
  symbol shown, the digits' length (`time_signatures`). Expected warnings: the 5 parts' m24 `duration 4 != 8` (half a
  measure before the repeat, as printed).
  Without noteheads, a font counts as the music font only if most of its glyphs are music symbols
  (`extract.music_font`): otherwise Capella's letter clefs and rests are found in the title's text font.

- `1918wewillrememberthem` (Capella through PrimoPDF, © 2018 Jeremy Rawson, freely distributable with
  acknowledgement): no reference, no test class yet. No program metadata: read through the font-family
  fallback (`capella3` font -> capella).

- `Victoria` (Finale NotePad 2002, PScript5 + Distiller, CPDL; reference exported by Finale 2014/Dolet): SATB,
  4 pages, 74 measures (1/296, `KNOWN`: Bajo m67, the PDF prints a stray hyphen between two words). Expected
  warning: m33 onsets (the Alto's eighths printed at the x of the Bajo's second half note).

- `WerrecoreOCruxTutti` (LilyPond 2.23 + Ghostscript; reference exported by Finale 27.4): 4 voices, 6 pages, 157
  measures in two sections, each opening with the voices' ranges (ambitus). 16/628 `KNOWN`: the second section's
  ranges as a quarter chord in the reference (m89), ties printed off a system end missing there (Contratenor), music
  ficta written there as words over the unaltered pitch (Contratenor m74/m80, Tenor m60, Bassus m77). Its lyrics were added to the PDF by
  hand with another tool, and the reference has none (`LYRICS`, `GROUPS = False`: it lost the bracket too).
  No warnings but the header.

- `IMSLP19716-PMLP46230-O_Magnum_Mysterium` (LilyPond 2.18 + Ghostscript, IMSLP): SATB, 3 pages, 74
  measures. **No independent reference**: the `.mxl` is ungrave's own output, checked by eye against the
  PDF (a regression snapshot; regenerate it only after checking a change on the proof). Expected warnings:
  the 4 parts' m74 `duration 8 != 4` (the final breve in a 2/2 measure, printed so).

Aim for reasonable, general rules (engraving conventions), not a 100% match: the reference set is
small and will grow; leftovers go to `KNOWN` with their reason. A byte-level check that the other
scores' outputs don't change (except intended differences) is the regression test that matters; check
that a conversion actually ran before trusting an "unchanged" result (`scripts/regress.py` does both).
`compare.py` doesn't check other directions/dynamics/articulations; compare those separately when touching
them. `<sound tempo>` values that aren't printed can't be recovered.

Encore has no ground truth, so it is checked by diffing against the previous output.

Encore:

The development PDF is *not* in the repo (it is in `tests/private/`); its description and expected
warnings are in `CLAUDE.local.md` (gitignored).

How to work on it:
1. Convert, then read the warnings. The per-measure duration check is the main self-test: almost
   every rhythm bug shows up as `mN: duration X != Y`.
2. `scripts/render.py out.musicxml`, then compare the PNGs with the source page rendered by
   `pdftoppm -r 110 -f N -l N -png in.pdf p`. For details, crop with `pdftoppm -x -y -W -H` at higher resolution.
3. Use `scripts/inspect_staff.py in.pdf PAGE SYSTEM STAFF [X0 X1]` to see what the parser found.
   Unrecognised glyphs show up in its `G` lines.
4. After any change, re-run the reference score and diff the MusicXML (ignore encoding-date and
   part ids) to catch regressions.

The owner checks results in MuseScore Studio (AppImage; not installed as a Flatpak). A file
in their score folder can be opened there by them.

## Encore backend: how the PDF encodes music

Seen: Encore 2012 through RAD PDF, Microsoft Print to PDF and PrimoPDF. Music font with Sonata's byte layout (=
Maestro's, `fonts/data/sonata.toml`, `extends = "maestro"`), under Encore's name "Anastasia" or as anonymous subsets
(`CIDFont+F1`, `TT...`): recognised by content (`fonts.identify`: a family named by no font is compared with its parent
on each one's main font, the one with most noteheads; a text font with one "notehead" letter had tipped the balance).
Read by `vector` (the old reader of its own, fitted to one score, is gone: its output on that score was matched, apart
from improvements: 30 more dynamics, slurs, voices).

- Staves, stems, barlines and the system bracket are glyphs ([symbol] `"line"` -> `LINE_GLYPHS`): `=` five staff-line
  segments (origin on the bottom line), `«`/`»` stem pieces, `l` barline pieces down the system, `”` the final
  barline's thick line, `[` the bracket. `extract.glyph_lines` reads each one's ink (`outlines.char_outlines`, matched by
  its decoded character: a notehead may share a stem piece's origin); `bar_contours`: every contour a thin
  axis-aligned bar, else it stays a glyph. Pieces end to end are one line (`merge_collinear`). The music font is the
  one drawing most line glyphs (`music_font`: a page of few notes had made the lyrics' font the music font).
  `find_staves` leaves out of a staff line a short piece of another width (the bracket hook, a 0.12 pt hairline).
- Up- and down-stem noteheads are different glyphs (`œ` down, `ˆ` up). A flag's origin is its notehead's
  (`FLAG_AT_HEAD`, [font]); `k`/`K` are 16th flags.
- Ties/slurs: each arc stroked in two halves, each stroked twice (`STROKED_ARCS`, `extract.stroked_arcs`: copies of one
  extent and pieces sharing an end point are one arc); a tie's body may be a filled rectangle along it (not a beam).
  A slur ends a little past its last note; without a continuation on the next system it ends on the last chord it
  reached (`runs_off`). The 0.12 pt cap of a tie running off the system is no lyric hyphen (`> 0.1 sp`).
- Dynamics stand on their staff's top line: a dynamic whose origin is inside a staff is that staff's.
- A `,` beside a tuplet number belongs to it (not a breath mark). `g` is a fall-off's wavy line (articulation
  `falloff` of the chord before it); a fermata at the end of a line from the chord before goes to that chord.
- `{` draws both dots of a repeat barline (`[symbol] repeat_dots` -> `REPEAT_PAIRS`; Maestro's 0x7B is something else).
- PrimoPDF fills beams with a 0.004 grey: fills within 2% of black are black (also Dowland's ties and bracket).
- A chord's accidentals may stand in several columns: one right before another that is attached, at the height of a
  head of that chord, is attached too (two naturals a third apart had made a key change; also removed false key
  changes in the Te Deum).
- Encore sets close syllables into each other ("Gon"/"Don"): a syllable is dropped as printed over another only
  inside one more than twice as wide. A text line right under another of its style, at its x, continues it.
- A letter that is a metronome note (Maestro's `q`) is one only in the music font, in `MET_FONTS`, or as a word of its
  own in a text with an '=' ("q = 66"): not in "Aquela que...".

## MuseScore backend: how the PDF encodes music

Creator metadata says "MuseScore Studio". Music font = Leland (SMuFL codepoints, U+E000 range); tempo
note glyphs are in a separate text font (LelandText). Staff space ≈ 4.22pt here; every tolerance is in `sp`.

- Glyph origin = the staff position (noteheads at their line/space, clef origin on its reference line,
  time-sig digits at center ∓ 1 sp). Pitch = round((yb - y)/(sp/2)) steps above the bottom line.
- Stroked lines: staff lines are horizontal 0.4pt lines, **one segment per measure** (merge collinear
  pieces; group 5 equally spaced lines with the same extent, comparing unrounded y). Stems are
  vertical lines of the same thin width (up stem at the head's right edge, down stem at its left).
  Barlines are thicker vertical lines (0.66; 0.76 for the double barline), drawn per staff
  through the gap below. Ledger lines and lyric hyphens are short horizontal lines (~0.66); a hyphen is ~0.6 sp long
  at x-height in the lyric row. Lyric extenders: thin lines at the baseline (ignored). The bracket: a thick vertical line.
- Beams: filled black polygons. A beam belongs to a stem when it crosses the stem's x between head and tip.
- Ties and slurs: one filled lens shape (`c` items) each; its first item's end points are the two tips.
  A slur and a tie can both join the same two notes. A slur may join two equal pitches: its tips stand over
  the heads' centres, ≥ 0.85 sp from them; a tie's are 0.73 sp off, at 0.55-0.64 of the head width
  (`links.slur_tips`, profile flag `SLUR_TIPS`, MuseScore only: Sibelius places ties otherwise). Arcs running off a system end are resolved
  across the break (`open_arcs` / `pending_cont` → tie if same pitch on the next chord, else slur).
- Lyrics: one span per syllable, but PyMuPDF sometimes merges adjacent syllables into one span
  ("denund", "ben,und"). They are split at character gaps > 0.04 em. A '-' typed inside a syllable
  ("Trä-") is kept as text, as MuseScore stores it.
- Header: title = largest text (lines joined), subtitle = other centred text, composer = right-hand
  block, lyricist = left. The footer is the text below the last staff's lyrics. Rehearsal marks are boxed bold text.
  Measure numbers are italic digits at the start of a system; italic digits elsewhere are tuplet
  numbers (MuseScore 4 writes them as text, not SMuFL tuplet glyphs). A tuplet bracket is two stroked
  2-segment paths (a line plus an end hook) on either side of the number; the notes/rests between the
  hooks are the tuplet. Without a bracket: the beam group, else the nearest run of n notes/rests.
- Text lines ("rit. - - -"): a stroked line with a dash pattern (`dashes` not `[] 0`) right after a text.
  They go through the hairpin plumbing as kind `'dashes'` (with the text as 5th element); MuseScore
  extends the line past the barline up to the next note, so an end before a measure's first note ends
  the previous measure.
- Short barlines (early-music editions: MuseScore's "short"/"tick" styles): a stroke of barline width shorter
  than the staff, at the same x on every staff of the system, is a barline of each (`tick_barlines`). So are
  barlines between the staves (Mensurstriche): a stroke across every gap of the system, from a staff's bottom line
  to the next one's top line without entering either (seen in a LilyPond edition). A note printed across such a
  barline (they don't cross the staves) is tied across it (`common.carry_over`, measures `open_bar`): its measure is
  overfull and the next short by the part after the barline, per voice and in a chain (the carried part may push
  the next measure's last note across its barline; a breve may cover the next measure); only when the measures then
  add up and both parts are plain note values.
- A range indication (ambitus) between the key and the opening time signature (MuseScore): noteheads before the
  opening time signature are not music.
- A time symbol (C, cut C) whose measures hold twice its usual length in every part through a run of measures
  means that length (cut C over a breve per measure: 4/2), judged per run (`common.measured_symbols`).
- A hairpin ending on the system's closing barline (continued on the next system) ends in the last measure.
- LilyPond 2.12 draws barlines as filled rectangles 0.84 pt wide: a tall narrow filled rectangle is a line. So is
  the thick line of a final barline (Capella 1.8 pt, LilyPond 2.9 pt: under 4 pt, over 5 times as tall), and a thick
  bracket (it made the SATB bracket groups of two scores).
- A font holding nothing but staff symbols of the profile in Unicode's private use area is a music font too
  (`music_fonts`): MuseScore 3.6 sets breath marks and dynamics in Bravura, the rest in Leland (its dynamics had
  been written as empty `<words>`). A text font never uses that area; LelandText mixes in '=' and digits. Metronome
  notes count as staff symbols there (MuseScore 3.6.2 sets its dynamics in LelandText beside the metronome notes:
  `read_page` makes those texts again); MuseScore 2's MScoreText (dynamics, segno, coda) is mscore's `extra_fonts`.
- Bravura and Petaluma under MuseScore 4.7: every notehead is the font's optional "oversized" glyph (U+F4BA-F4BE,
  smufl.toml); Petaluma's time digits stand at center ∓ 2 sp (origins on the outer lines): a time signature is a
  numerator above the centre and a denominator as far below it (0.6-2.3 sp), not a fixed ∓ 1 sp (a small capella
  "3 over 1" proportion at 0.66 sp is read now too).
- A dynamic's letters may be kerned into each other's advance boxes (MuseScore 2's "fp"): a run continues with any
  glyph whose origin is right of the previous one's, ending under half a space after its box.
- MuseScore 3.6 draws a vocal score's barlines staff by staff, as short as stems and more of them: the page's
  `stem_w` (the commonest short vertical) is then the barlines' width; a thick bracket line is one over 2 `stem_w`.
- Measured tremolos: strokes are short filled parallelograms centred on the stem (a beam, even a partial one,
  starts at its stem): counted as `Note.tremolo`, not beams, written as `<tremolo type="single">`. A tuplet number
  at a single tremolo chord applies to it (six 16ths of tremolo in a beat: a dotted quarter in a 6:4 tuplet).
  Strokes drawn as one glyph: table role `[tremolo]` (value: strokes; Maestro `!`/`@`/`æ`, SMuFL U+E220-E224),
  across the stem between head and tip, or over/under a stemless head; in the wizard's/GUI's role menus.
  A tuplet number at a tremolo chord is its tremolo's only when it equals the tremolo's notes (a dotted quarter with
  two strokes: 6) and stands beyond the stem's tip. Two-note (fingered) tremolo: strokes between the stems of two
  consecutive chords touching neither: each note half its printed value (a 2:1 time modification, as MuseScore
  exports it), `Note.tremolo2` -> `<tremolo type="start"/"stop">`.
- Tuplet numbers between two staves (learned with an orchestral score): what confirms a number (a bracket, a beam group
  of n with the number on the beam's side, a tremolo of n notes) is looked for on its own staff and on the neighbour
  on its side before the looser rules (nearest run of n) on its own staff: a triplet's number under the clarinet had
  gone to the violins' tremolo chord below it.
- Arcs, flags and text lines between staves (same score): an arc goes to the staff whose noteheads its tips touch
  when that one has more of them than the staff nearest its middle (a tie under a low note on ledger lines); a flag
  outside the staves to the staff of the head at the other end of its stem; a text line in the gap between two
  systems whose text and line end stand at the x of one of the upper system's to the upper system ("dim." under
  each staff). A rest at the x of a stemless note means two voices, even at its normal height (a half rest under a
  whole note). Tests: `INVISIBLE_DASHES` lists a reference's text lines printed without dashes (read as words).
- A tuplet number between two staves that matches no notes on its nearest staff goes to the neighbouring staff on
  its side (a low passage of the staff above).
- Other SMuFL notehead shapes (x, diamond, triangle...: whistled, spoken notes, harmonics) are read by their value
  (smufl.toml); repeat barline dots are SMuFL `repeatDot` (`[symbol] repeat_dot`), not the augmentation dot.
- Courtesy time signatures: `build` emits `<time>` on change (`time_on_change`), because MuseScore doesn't
  repeat the time signature at system starts.
- Each staff is read with its own staff space when it differs from the page's (smaller staves).

## Finale backend: how the PDF encodes music

Seen: Finale v27 printed with "Microsoft: Print To PDF" (title metadata ends in `.musx`; fonts are
anonymous `CIDFont+Fn`). Same layout ideas as MuseScore, so `finale.py` only supplies the `MAESTRO`
profile for `vector`.

- Maestro is a symbol font: glyphs come as U+F000 + byte; decoded as Mac Roman they are the usual
  Maestro/Sonata characters (`œ` black, `˙` half, `w` whole; rests `∑ Ó Œ ‰ ≈`; clefs `& ? B V`
  (`V` = treble-8); `c` common time; flags `j/J`; `U/u` fermata above/below; dynamics `f p` with `( )`
  and spaces around them). Glyph bboxes are line-height tall: only their x extent is usable.
- Staff lines, stems and barlines are all 0.72pt stroked lines (a smaller staff: 0.6). A barline covers
  a whole staff and has no notehead at either end (`finale.verticals`); segments of two staff groups may
  overlap at one x (same barline). The end of a bracket touches the top/bottom staff line: segments
  shorter than 5pt are left out of the staff-line merge.
- Beams: filled paths, often two rectangles in one path: one beam per subpath.
- Ties: filled lens shapes (as MuseScore). Braces: two filled `clcl` halves left of the staves, > 2.5 sp
  wide (merged); brackets: narrower `cclccl` shapes. Curves left of the system are never ties.
- Staff groups: brackets are narrow filled shapes left of the staves (`cclccl`), square brackets
  (sub-groups) stroked 3-line paths; a bracket may hold a single staff. `read_system` stores each system's
  groups (system staff indices, also MuseScore's thick-line bracket) in `SystemRead.groups`;
  `part_groups` maps those of a full system to part indices for `score.make_score`. The test
  `test_groups` compares the part-list grouping with the reference.
- Braced staves are one part: the label beside the brace names all of them, each gets `staffno`;
  `assign_parts` matches staves by (label, staffno), and `score.make_score(braces=...)` makes them
  one `ScorePart` (one `<part>` with `<staves>`).
- Two voices (Finale layers) on a staff: rests ~3 sp above/below the center, or up- and down-stem chords
  at one x, or shifted by a head width for a unison/second (`staff.layer_voices`). Voice 1 = stem up /
  rest above; two chords with stems the same way at one x: the upper one. A rest where one voice has a
  chord is the other voice's; a rest at its normal height goes with the nearest chord of its value. A note shared by both voices is printed twice at one place, one copy per stem. A
  stem that ends at a head beats one that only passes through it or whose tip is within 2 sp of it.
- Lyric hyphens are text tokens `-` between syllables; close syllables are set without spaces ("vis-ce-ra"):
  every '-' after a letter ends a syllable (measured: see the lyric hyphen convention).
- Finale NotePad 2002 through a PostScript driver (PScript5 + Distiller): Maestro comes as Mac Roman text
  (no U+F000), the title is "Finale NotePad 2002 - [x.mus]". Every line is a bundle of parallel hairlines
  0.06 pt apart (one device pixel), split over several paths: `extract.merge_hairlines` makes staff lines,
  stems and barlines of them, `hairline_beams` makes beams of bundles ≥ 1 pt thick (slanted ones too).
  `merge_slants` does the same for hairpins' lines (each hairpin was read four times).
  Arcs are curves flattened into filled polygons of many points (read as arcs: beams have 4).
- `compare.py` ranks each part's verse numbers (Finale 2014 exported a part's only verse as verse 2). Measure numbers are italic digits (also mid-system).
- Dynamics and text expressions sit ~4 sp below their staff, about as far above the next one: they go to
  the nearest staff with the staff above counted 0.5 sp nearer (`dyn_above_bias`).
- The page-1 header has "Score" (part name) and the movement title at the left, larger than the
  composer line: they are not the lyricist.

## Sibelius backend: how the PDF encodes music

Seen: Sibelius 7.5 through a PostScript driver and Distiller (fonts named Opus, OpusSpecial, OpusText).
`sibelius.OPUS` is Maestro's profile with changes:

- Opus is a symbol font with Maestro's byte layout (U+F000 + byte, decoded as Mac Roman). OpusSpecial
  (an `extra_fonts` music font, decoded per font) holds the rest dots (0xAA), the octave '8' of a clef
  as a separate glyph under it (0xDC, `CLEF8`), brace glyphs (0x7B; origin at the bottom of the lower
  staff, height = font size: `BRACE_HEIGHT`) and bracket ends. Dynamics are letters in the text font
  OpusText. OpusSpecial 0x65 is the small notehead of a voice's range (read as nothing). Glyph boxes are
  advance widths: an accidental's box ends where its notehead starts, and an up stem stands up to 40% of
  the head width inside its box.
- Stems (0.42) are thinner than barlines (0.66). Staff lines: one stroked path of five lines per staff.
  Braces: filled shapes running exactly from the first staff's top line to the last staff's bottom line
  (a bracket's hooks reach beyond: that is how they are told apart), or brace glyphs.
- Voices: a voice may enter or leave mid-measure; until the first place where two voices sound together
  it is one voice (`common.single_voice_runs`). The reference's voice numbers are arbitrary.
- Staccato dots are centred over/under their notehead; an augmentation dot follows its head at its
  height, in the space below for a lower-voice line note; each dot belongs to one head (a column with as
  many dot rows as heads pairs them top to bottom).
- Lyrics: a syllable continued from the previous system may sit a little higher than its line ("- nug!"):
  rows of one staff side by side are one verse. A notehead between two staves goes to the staff whose
  ledger lines it needs are drawn.
- Ties: an arc between consecutive equal pitches is a tie, even drawn ~2 sp above the heads (stem side).

## Capella backend: how the PDF encodes music

Seen: a .capx score through the Bullzip PDF printer (title metadata ends in `.capx`).

- The music font is embedded as anonymous TrueType subsets (TT12o00, TT14o00...), one per staff size,
  in Capella's own Latin-1 encoding: `Â` black, `‰` half, `„` whole notehead; rests `I` whole, `J` half,
  `K` quarter, `L` eighth; `Q` flat, `R` natural, `S` sharp; `A` treble, `E` bass clef, `˛` the '8' of an
  octave clef; `Ê`/`Í` eighth flag up/down; `.` dot and staccato; time digits. Subset names change per
  PDF, so every font with noteheads is a music font (`music_fonts_by_heads`).
- The dot glyph's origin is at its note; the dot is drawn at the right end of its wide box
  (`DOT_IN_BOX`, applied at read time).
- Stems and barlines are thin filled rectangles of the same width (read as lines; told apart by
  `layout.same_width_verticals`). Beams: filled rectangles or 4-point polygons, steep ones included
  (a beam's thickness at the stem is measured, not its box).
- Ties/slurs: filled-and-stroked lens shapes starting with a short end cap: an arc's tips are its
  leftmost/rightmost on-curve points.
- The clef, key and time of the piano staves are drawn twice: duplicate glyphs (other than noteheads
  and rests) are dropped. Two identical rests at one place are one per voice.
- Dynamics (`f`, `p`, `s`...) and fermatas (`u`) are letters of a text font: `TEXT_SYMBOLS` turns such
  spans into glyphs. Measure numbers are boxed digits (not rehearsal marks).
- Lyrics: a hyphen is typed at the end of a syllable ("A-" then "mor"): measured (lyric hyphen convention).
- Header lines sit close to the first staff: header = more than 6 sp above it, or more than 2.5 sp and
  aligned like a header line (centred, flush right, left of the staves); a line aligned right under a
  header line continues it.

## Shared rules learned with Capella (vector)

- Clef changes inside a staff: clefs after the opening one are `Staff.clefchanges` (x, clef), each in force
  after its x (`Staff.clef_at`): MuseScore draws a change at a measure's start before its barline. A clef with
  no note or rest after it is a courtesy clef at a system's end (ignored). Each note carries its clef
  (`Note.clef`); a measure's clef is the one in force at its start, a change inside it is written before
  the first note it applies to.

- Beams belong to a stem from its tip inward (a beam crossing a stem further in is another voice's);
  a long beam reaching only one chord of a staff belongs to another staff.
- Chords joined by a beam are one voice (following a chord placed by a neighbour at the same x).
- In a measure with voices, the timeline comes from the fullest voice; the others, voice 1 included,
  are placed on it by x (`score.StaffWriter.place_events`).
- A tie into another voice goes only to the very next chord.
- A tie is a level arc whose two ends are at the tied noteheads themselves (the head of each chord
  nearest to the arc's end), each pair of consecutive equal notes being a tie; an arc from the top of
  one chord to the top of the next is a slur even if both chords share a pitch. When two voices have a
  chord where an arc starts, either may hold the tie.
- Staff space: averaged over the four gaps; a staff uses its own space when it differs by > 2%.
- Dynamics must be valid MusicXML names, else warned and dropped.
- Tuplet brackets: a bracket over two voices belongs to the voice on its side (above the staff: stems up and
  rests above the middle line). Bracket halves drawn alone: slanted lines, or horizontal ones with a hook (a short
  vertical line) touching one end. `score.tuplet_ends` says where each voice's tuplets start and end.
  A bracket holds n notes, or fewer making n equal units of a plain value (a quarter and a half under a 3); a note
  is under it from its head's centre (MuseScore 3 starts a bracket there).
- Three voices at one x: two with stems the same way drawn like a chord (two overlapping stems at one x,
  Sibelius) and a third with its stem the other way: the pair is read as a chord (only two voices are written).
  Without the third voice, overlapping stems stay two voices (Finale, Capella: the references agree).
- Early music (learned with CS-015): an incipit (short staff left of the first system, at the height of one of
  its staves: original clefs) is set aside with what is drawn on it (`split_incipits`). Without any time
  signature, a measure lasts as long as its fullest voice over all parts (`common.fill_unmetered`, `senza`):
  the duration check then reports a part that falls short; written as a hidden `<senza-misura/>`. Opus: `›`
  breve head, OpusSpecial 0xF2 breve rest. Barlines as thin as stems are found when they run exactly from a
  staff's top line to its bottom line with no notehead at either end (a head anywhere across the line's x).
  The voices' ranges (small notes before the first note) are ignored (small, stemless, before any normal chord).
- Repeats: a repeat barline is a barline with two dots (the augmentation-dot glyph) in the spaces either side of
  the middle line, before it (end) or after it (start); the dots are removed from the staff's glyphs
  (`StaffRead.repeats`). Voltas: a horizontal line above the system's top staff with a hook down at its start and
  the number ("1.", "1, 2.") inside (`read_voltas`, `SystemRead.voltas`); a bracket without a number at the
  system start continues the previous one; no hook at its end = open (`type="discontinue"`, `StaffWriter.endings`).
  Written in every part; `compare.py` compares them per measure.
  Only seen in CS-015 (Opus dots): MuseScore's SMuFL repeat dots, forward repeats and open/continued endings
  are untested.
- Composite rhythm (idea from Sapp's SCORE paper): `common.check_onsets` warns when events at the same x (1 pt)
  on two staves of a system get different onsets. Only voice 1 of measures it fills (others are flagged by
  the duration check, or are padded by x anyway). It catches misreadings that keep the measure total.
- Two rests at one x are one per voice, the upper one voice 1 (stacked rests of two voices, or Capella's
  rest printed twice at one place); height alone fails when the upper rest is near the middle line.
- Header vs tempo: a text more than 6 sp above the first staff is a header line unless it sits over the music
  (starts > 2 sp after the staff start, within 12 sp above, not centred/flush right): a tempo text. A text
  just above a metronome mark that starts near it is the mark's label ("Joyfully..." over "(q=100)").

## Sibelius 2022 and parts without labels (learned with the Te Deum)

- Sibelius dynamics may also be typed in the italic text font ("f" in Times): `ITALIC_DYNAMICS` reads an
  italic span spelling exactly a dynamic as one. Metronome notes are OpusText letters (q, h, e, w, x):
  `MET_NOTES` limited to those fonts by `MET_FONTS`, since they are ordinary letters.
- Sibelius 2022 names its fonts OpusStd, OpusSpecialStd, OpusTextStd and maps them to Mac Roman text
  ('œ' as U+0153, not U+F0CF): `sibelius.byte_of` handles both encodings. OpusStd `∫`/`‹` are the double
  flat/sharp; OpusSpecialStd `<`/`>` the parentheses of a cautionary accidental. Tuplet numbers (and
  fingerings) are digits of OpusText: a number set as text is a tuplet only if a bracket or a beam
  group of that many notes confirms it, else it stays text. Bracket halves may be single slanted lines.
- Additive time signatures (2+3+2+3/8): `TIME_PLUS`; written as printed, the measure lasts the sum.
  Numerator glyphs are grouped by touching boxes, not by origin distance.
- An upbeat (first measure equally short in every part with music) is written as measure 0,
  `implicit="yes"`; a hidden part's rest there lasts the upbeat.
- A measure split in two by a barline (a double barline at a key change mid-measure, Sibelius numbering both halves
  as one; a line broken at a half-barline, LilyPond): two consecutive measures each equally short in every part
  with music, together one measure of their meter, are written as N and an implicit `NX` (`score.short_measures`); no duration warning. Verovio counts the `NX` in its displayed numbers.
- Sibelius's Helsinki fonts (HelsinkiStd, HelsinkiSpecialStd, HelsinkiTextStd; Sibelius 26 on macOS through Qt,
  creator "Sibelius version ...") have Opus's layout: they are in `opus.MUSIC_FONTS`/`SPECIAL_FONTS`/`TEXT_FONTS`
  (they had gone to the finale backend through the maestro family).
- A tuplet number set as text (OpusText) with no bracket and no beam group of n notes: n consecutive notes of one
  value, at least two of them beamed together (vocal beaming breaks the beam at a syllable), in one measure with no
  rest between, centred under the number within a space, are its notes.
- Lyric rows are chains of syllables less than 1.5 pt apart in height: Sibelius sets a syllable a little lower than
  its line (0.45 pt), or a whole line as a staircase of small steps; a fixed window from the row's first height
  had made extra verses of them.
- `assign_parts`: labels first; otherwise `PartProfile.match` picks, for the system's staves, the
  order-preserving choice of parts with the right clefs, ranges near each part's (seeded from the
  systems with every staff) and the previous system's parts. A part's name is the label seen for it
  anywhere. Groups and braces come from a system whose staves are all real (`full_system`; staves
  filled in for hidden ones are marked `filler`), and filler rests skip the empty space after the last
  barline.
- A level arc from the last note of its voice that ends near another voice's chord continues into the
  next system (Sibelius ends ties well before the system end).
- A '-' after a letter splits a lyric span (LYRIC_HYPHEN_SPLIT) only when letters follow it in the word: "ab-," ("ist
  ab-, ist abgefallen") is a word broken off, one syllable as printed.
- Syllables in another font of the lyrics' size (an editor's italic underlay: whole lines, or words in an upright
  line) are lyrics where they stand on a lyric row (a syllable's baseline on their staff, or a height below a staff
  where the score has lyrics), if the row is dense enough for lyrics (words >= a quarter of the staff's notes, at
  least 2): otherwise expressions of the staff below ("(cresc.)" beside a stray syllable stays one). A syllable
  printed mostly inside a wider one on its row (a stray character, an italic "d" over "Her-") is dropped with a
  warning; the line is kept (alignment used to fail and drop the whole line).
- capella3Regular (Capella through a Qt printer): "U" is the breve head |=| and "u" the fermata, unlike
  capella.toml; its name is stable, so `music_fonts_by_heads` is off (with "U" a notehead, any text font with a
  capital U would be a music font) and `TEXT_SYMBOL_MAP` is empty. A final note printed as two breves side by side
  is read as two breves (flagged by the duration check). Its "U" also inherits capella's fermata through `extends`:
  a notehead character is never read as an articulation (every breve had a fermata). A fermata over such a two-breve
  final note is the second one's. Capella may also draw these breves with lines, |=|, two thick bars between two thin
  verticals (the inner ones longer, stems): `extract.drawn_breves` (in `read_page`) makes them the font's breve glyphs.
- Lyric hyphen convention, measured per page (`texts.lyric_convention`): hyphens drawn as short lines in the
  lyric rows (MuseScore: a '-' typed in a syllable is then text, and spans are split at character gaps,
  `LYRIC_GAP_SPLIT`), or typed as '-' (Finale, Sibelius, Capella: every '-' after a letter ends a syllable,
  `LYRIC_HYPHEN_SPLIT`/`LYRIC_DASH_HYPHEN`). A page with neither: the score's.
- Stems as wide as barlines (`same_width_verticals`: Finale, Capella, Finale with Opus) or thinner, measured
  per page on the probable barlines (`layout.thin_barlines`).
- Self-assessment, local and reference-free (`vector.assess_system`, run on each system in order once
  all are read: `vector.assess`): rhythm (a voice overfull, or a measure no voice fills inside the system;
  voices entering/leaving mid-measure merged by `common.lone_voice_run`, as `single_voice_runs` does later;
  without a known meter, staves disagreeing), onsets (events at one x on two staves starting at different times),
  and the warnings logged while reading the system, by category. Total: lower is better, 0 = clean. A side
  channel (`Log.assessment`, never warnings; an error in it is recorded, never raised). `read_system` takes the
  page state it changes as arguments (text kinds, labels, dashed lines, groups) so that a system can be read
  again on copies of it (plan: trying other settings on one system). Known blind spot: a voice starting late
  without printed rests (padded by x in `score.py`). Tests: `MAX_ASSESSMENT` per score.
- Under a staff, lyric rows (verses) are at most 1.8 text sizes apart; a row after a wider gap is lyrics only at a
  height (below its staff, in sp) where the score usually has lyrics (a tenth of its rows at least, `Conventions.lyrics_at`: a score of many
  crowded staves has a row at any height somewhere), else a staff
  text over the next staff ("sifflé"); under the page's bottom staff, the footer. A row in another font (an editor's underlay) where
  the score seldom has lyrics must hold four words (a line of text, not "poco cresc.").
- Lyrics need density: the dominant text style below the staves is the score's lyric style only once a page shows
  it with about one word per four noteheads of the staves it is under (vocal pages: 0.5-1.5; an instrumental
  score's "cresc.", "con sord.": 0.05-0.2). Confirmed on one page (`Conventions.lyric_styles`), it holds
  for all, the sparse ones (a few "doo"s under many notes) too, and a page whose dominant style is rejected uses it. Never confirmed: no lyrics, the texts
  are expressions.
- Dynamics' staff, learned from the page, else the score (`links.dynamic_votes`, `conventions.dynamics_side`): the dynamics whose staff is certain
  (under a system's last staff, over its first one; between two systems only when clearly nearer one) vote for
  the side their kind of staff takes them on, kept apart for staves with lyrics (dynamics above: the lyrics take the
  space below) and without (below); editorial dynamics in parentheses don't vote (often set apart, above). A dynamic
  in a gap goes to the upper staff if its kind takes them below and the lower one's doesn't take them above (and
  the reverse); else the profile's prior (nearest, `dyn_above_bias`). "Between a piano's staves: the upper one's" was tried
  and dropped: the references disagree (Finale's and Sibelius's have them on the lower one). Gradual dynamics written as words
  (`DYNAMIC_TEXT`: cresc., dim., decresc., also in parentheses) and dashed lines without text are placed like
  dynamics; other texts (con sord.) go to the staff below them. Our earlier data was mostly vocal (dynamics above).
- Dashed lines continued across a system break: a line starting before its staff's first note, without text or
  with its text in parentheses ("(dim.)", MuseScore's continuation text), extends the part's previous line.
- Fermatas over rests are read (the fermata goes to the rest under it when no note is); with neither, a fermata
  within a staff space of a barline is that barline's (`StaffRead.bar_fermatas`, MusicXML `<barline><fermata>`). Checked
  by a unit test only (the score it was made for had breves drawn with lines, read since). The footer is
  below the music's lowest lyrics, dashed lines and dynamics (a "cresc." under the last staff is not a footer).
- Bracket ends (SMuFL U+E003/U+E004, `BRACKET_ENDS`) are known glyphs that join nothing: their boxes are
  line-height text boxes that reach a tightly packed next system (they had merged a page's systems).
- Defaults for all profiles since they change no test score: `ITALIC_DYNAMICS` (an italic span spelling
  exactly a dynamic is one) and voices by `layer_voices`. `text_tuplets` stays a backend setting: Finale's
  italic digits mid-system may be measure numbers (a tuplet where a beam group confirms it).
- `compare.py` rounds durations to 1/96 quarter (Sibelius exports triplets as 0.6640625) and counts
  measures by position (a pickup is numbered 0 or 1).

## Learned with NoteWorthy's font and a Capella 3 font

- Beams drawn as one polygon per pair of stems (NoteWorthy): pieces meeting end to end at the same height and
  slope are one beam (`extract.merge_beam_pieces`, in `read_page`); otherwise the middle note counts it twice.
- A barline every other staff of a system (at least two) has is added to a staff lacking it
  (`layout.missing_barlines`): NoteWorthy drew one stopping short of the staff below.
- A flag belongs to a stem when its origin is at the tip or along the stem above the head's space (NoteWorthy's
  stem-up flags have their origin 2 sp below the tip).
- Flags stacked on one stem add up (distinct glyph positions): Finale (Petrucci) draws a 16th as the 8th flag `J`/`j`
  plus an extension flag (byte 0xF0 stem down, 0xFB stem up; `flag` = 1 each in maestro.toml), more for 32nds.
- A metronome note drawn in the music font (Capella's `Ø`, a quarter note with its '='), not a staff role of the
  tables: made a text in `read_page`, splitting a text span it stands in ("Slowly (    60)": the note sits in the
  blanks); a metronome run with no '=' at all takes the number right after the note.
- Time symbols: `TIME_SYMBOL_DY` (origin below the middle line, NoteWorthy 1), as `TIME_DIGIT_DY`.
- Under a page's bottom staff, lyric rows end at a gap over 1.8 text sizes: a line in the lyric style below it is
  the footer ("This edition ...").
- Notes drawn as one glyph, head and stem (Capella's capella3 font: `¢`/`£` black up/down, `Æ`/`°` half): table role
  `[note]` = [head, "up" | "down"] (`NOTES`). `layout.split_drawn_notes` reads such a glyph as its family's notehead and adds a stem
  with the page's stems: 3.5 sp from the head's centre (the engraver's length, measured on the glyphs), at the head's
  right edge going up, its left edge going down. A character another staff role also claims is read as that (a family
  `extends` another by adding meanings: capella3Regular's `°` is a breve rest, its half note stem down `¡`; the two
  fonts draw the same glyphs, as their shape signatures showed). The survey's shape
  hints `stem up`/`stem down` (ink about a head wide, half a head beyond the origin on one side, a stem's length on
  the other: a flag doesn't reach past its origin) make the wizard guess it; SMuFL `noteQuarterUp`... too. The
  wizard's and the GUI's role menus have it (`ROLE_KEYS`, `CHOICES`). Not handled: flagged notes as one glyph.

## Percussion and notehead shapes (learned with a Finale score with percussion)

- One-line staves (`layout.one_line_staves`, from `find_staves(hl, vl)`): a long line, not one of a five-line staff,
  as long as a five-line staff of the page and starting where it starts, crossed by a vertical line at its end (the
  closing barline; a thick final one's centre stands inside the staff's end). Read as an `Staff(lines=1)`: a
  five-line staff whose middle line is its line (positions, centre and area as usual), its staff space the page's.
  Its barlines need only cross the line (`Staff.bar0`/`bar1`, the drawn extent, used by `staff_barlines`,
  `same_width_verticals` and `left_shapes`: a bracket's hooks reach past a one-line staff's line, not past the
  virtual five lines; it had made the percussion staves one braced part). Finale draws a one-line staff's barlines a
  space beyond its line.
- Clef `percussion` (Maestro `ã`, SMuFL unpitchedPercussionClef1/2); on a one-line staff it is `percussion1` (also
  the default there: no warning), written with `<staff-lines>1` (a `StaffLayout` in the measure where it starts;
  a hidden staff's layout shares it). Positions as the treble clef's; a one-line staff's line is E4 (MusicXML counts
  lines from the bottom; MuseScore round-trips it so). Notes under a percussion clef are written as
  `<unpitched>` (display step/octave), each position a part uses an instrument of its own (`<score-instrument>`,
  `<instrument id>`), named after the part and the position ("Shaker F4"). Checked in MuseScore 4
  (`mscore4portable -o x.pdf x.musicxml`, QT_QPA_PLATFORM=offscreen): without instruments it places unpitched notes
  by its default drum set, not as written (they came out above/below the line, on ledger lines); an instrument
  named like one of MuseScore's own ("Shaker", "Bongos", also "Shaker 1") gets that instrument's drum set, whose
  normal heads and down stems override the printed ones. Percussion notes carry their stem direction as printed
  (`<stem>`; pitched staves still leave it to the readers). Filler measures of a part not seen yet take the
  clef of its first system (they were treble: Bongos came out on a treble staff; Te Deum's solo staves now start in
  treble 8), and a percussion part has no key (fillers had the system's).
- Notehead shapes: a `[notehead]` value is the kind then the shape, as MusicXML names it ("black x", "half diamond",
  "black inverted triangle"; `tables.HEAD_SHAPES`, `head_value`); `tables.load` splits it (`split_heads`) into
  `NOTEHEADS` (kinds, as before) and the profile's `HEAD_SHAPES`; `Note.shape` -> `<notehead>`. smufl.toml gives the SMuFL shapes theirs (moon, triangle right: none in MusicXML). The
  glyph tool: `smufl_role` gives SMuFL names' shapes, the wizard's/GUI's notehead menu offers the common shapes and
  takes any typed one (`=whole slash`), and the survey's `x-shaped` hint (`glyphs.x_shaped`: on the outline's grid,
  the corners and centre inked, the middles of the sides not) guesses "black x".
- An articulation value may name several drawn as one glyph ("accent staccato": Petrucci 0xDF), split when attached.
- Staff names printed above a staff at the system's start (Finale's percussion, "Tenor" over a staff entering
  mid-score): bold upright words starting at the staff's start before its first note or rest, within 4.5 sp above
  it, for a staff without a left label; not a text printed again at its x over another staff (Sibelius repeats a
  tempo word, "Ruhig", over a staff group).
- Measure numbers may also stand below a system's last staff at its start (Finale: small upright digits about 3 sp
  under it, before the clef ends): they had been read as figured bass ("4 5") or words.
- Metronome numbers may be approximate: "= ca. 100" (also c., circa, approx.).
- Font programs: a PDF may embed hundreds of subsets of one font under one name (Finale through iText); a character
  whose glyph several of them fit by advance width is taken when they all draw it alike (`outlines._traced`): the
  survey had no outlines for them.

## Piano voices and string marks (learned with two MuseScore PDFs of a piano piece and a string quartet)

- Voices (`layer_voices`), each an engraving convention: stem-up and stem-down chords whose heads overlap (dx under
  0.8 head width: crossed voices, their stems in one line) are two voices; so are two chords of different values at
  one x with their stems the same way (one voice has one chord at a time), and two stemless notes of one pitch whose
  second head starts inside the first's box (a unison; Capella's final note as two breves 1.08 head widths apart stays
  two notes). A rest at the x of a stemless note: the upper one is voice 1 (a half rest on its ledger line over a whole
  note); a stemmed chord with a stemless one at one x takes its voice from its stem.
- A stemless chord holding a second has one head beside the others (a head width): the neighbour of the same value a
  step away is the same chord; arcs take a chord's middle over all its heads.
- A notehead goes to another staff than the nearest when its ledger lines say so, up to 8 sp away (was 4: a piano's
  high chords 5 sp above the right hand). An augmentation dot outside the staves goes to the staff of the head it
  follows (a cello's dotted note above its staff, nearer the viola's).
- SMuFL rests on a ledger line (U+E4F3-F5); bowings and harmonics (`up-bow`, `down-bow`, `harmonic`: MusicXML
  `<technical>`, `musicxml.ARTICULATIONS`; Maestro 0xB2/0xB3, and its staccatissimo wedges 0xAB/0xD8); arpeggio wiggles
  (`arpeggio`: a column of segments left of a chord, its heads within it -> `<arpeggiate>`); the trill wiggle is
  [blank] (the "tr" is read). Not read: ottava lines (U+E510), a rest printed once for two voices, tuplets whose
  number is printed only on the first group.

## Grace notes, cue notes, multi-measure rests (learned with a book of parts and a MuseScore SATB score)

- Small noteheads (under 0.85 of the normal head size) are read like the others (stems, beams, flags), then: in a
  measure with no normal-size chord they are cue notes (`Note.cue`: in the measure's time; written with
  `<type size="cue">` and `<cue/>` without `<tie>`, as MusicXML wants); else a small chord with
  a stem just before a normal chord (6 sp, same measure) is a grace chord of it (`Note.graces`). A short slanted
  stroke across a grace chord's stem (`PageGraphic.strokes`, MuseScore 4) is its slash (`Note.slash`, acciaccatura): the
  references agree (slashed and plain ones). A small clef in a cue passage is an ordinary clef change.
- Multi-measure rests (`layout.multi_rests`): a thick horizontal bar (0.4-1.5 sp thick, stroked or filled, level) on
  the middle line, the count above the staff over its middle (time digits of the music font, or a text). Its end
  strokes, 2 sp tall, had been read as tick barlines (a one-staff system: every staff has them): they leave the
  barlines. A rest `multi=N` in its measure; `build` makes N measures of it (the first one `multi`);
  `<multiple-rest use-symbols="no">` is written on the first.
- Dynamics side by side (MuseScore's "f mf", the mf 0.5 sp after the f): a run spelling no dynamic is split into the
  fewest dynamics it is made of (`split_run`).
- A single part without any label (an instrumental part: its name is in the page header) gets no part name, not
  "Part 1" (warnings still call it so). A book of parts (a part per page or pages, each from m1) is read as one
  part, its parts one after the other: not handled as parts.

## Clusters, two choirs (learned with a Finale double choir score set in MaestroWide)

- An arc from the previous system ends before the first chord's accidentals, several columns of them in a cluster (up to
  8 sp from the chord, over the usual 3 sp). With accidentals out of its heads' reach it goes to the staff whose first
  chord it ends at, not simply the nearest (notes on ledger lines).
- A cluster may hold two heads side by side on one staff position (G flat, G natural): their accidentals go to them in
  order, and each has its own tie (`common.numbered`: rank of a note on its staff position, in the key of the ties). A
  head needing a stem and having none, touching a stemmed chord a step away, is that chord's third column; three columns
  of stemless heads are one chord (two in unison stay two voices).
- More arcs running off a chord than it has notes: a tie each and a slur, even where the next system shows no
  continuation of one of them (`resolve_open_arcs`).
- Cautionary accidentals of a system's first chord are no key signature: `acc_next_to`/`acc_attached` count a chord's
  displaced heads (a head width further). The dots of a chord with a second are no dotted barline, likewise.
- A rest between two notes of one beam is moved out of the beam's way: not a second voice, in a measure where no two
  events share an x.
- A bracket's name ("Coro I": left of the staves, at the bracket's middle, between two staves, every staff having its own
  label) is the group's (`Group.name` -> `<group-name>`), not a part's label. `PartProfile.match` uses it for a system
  with fewer staves whose labels are ambiguous ("Coro I + II": the parts of Coro I).
- Maestro's metronome glyphs: `e` eighth, `k` dot (`met_dot`, only in the music font: else a letter), `»` the '=' ([blank]);
  `∆` is the half inverted triangle, its stem at its middle. Checked by drawing MakeMusic's fonts: MaestroWide, Petrucci
  and Broadway Copyist agree; Engraver (all four), Jazz (`k`, `∆`) and Encore's layout (`k`, `»`) don't ([unset]). Words after a metronome mark's number ("q = 96 rit. - - -") are a text of
  their own.

## Scores put together from several sources, dashed lines (learned with a long vocal score, a LilyPond and a MuseScore one)

- Black is a fill whose components are all under `vector.NEAR_BLACK` (0.1; a publisher's was (0.011, 0.015, 0.022), over the
  earlier 2%: no beam, arc or brace was read). Marks written on a page by hand were 0.29 grey: not read.
- Orso (OrsoStd, OrsoSpecial, OrsoText) has Opus's layout (`fonts/opus.py`'s names; a font family's `[blank]` replaces its
  parent's: opus.toml repeats Maestro's). OpusSpecial 0xBC/0xBD: staccatissimo wedges.
- Dashed slurs drawn as one small filled shape per dash: `extract.dashed_arcs` joins a chain of four or more; written
  `line-type="dashed"` (arcs with both ends on one system). Slurs are paired by a number of their own (`ARC_KEYS`), not by
  `id()`, which a later page's arcs reused. A slur still open more than two systems later lost its end: dropped with a
  warning (`score.Slurs`, `Span.since`); a slur end rather takes a start from its system or the one before.
- Dashed vertical strokes between the staves (`PageGraphic.vdashed`, LilyPond) are only candidates for `tick_barlines`' Mensurstriche,
  never stems. `common.carry_over` splits rests printed across such a barline too.
- A brace glyph stretched to its staves: its height is its box's over the font's line height (the span's size is the mean
  of both scales). The score's only braced part is the system's only brace, whatever its clefs (`assign_parts`). A label
  naming several parts ("S." in two choirs) limits `PartProfile.match` to them, the first's preferred; the staves of one
  bracket are of one group.
- A page whose staves hold no music while other pages are read (a page from another program): `shapes.decode_page` reads each
  *glyph* by its shape (`PLACED` in that page's profile), not each character: three renumbered subsets shared one font name
  and the same codes. The lyric hyphens drawn in its music font are the token `‐` -> a line. If that fails the page is left out
  with a warning (its notes are pictures or outlines), as are scanned pages after the first page of music (`is_scan`).
- Numbers in boxes: measure numbers (Capella) when most count the measures, else rehearsal marks (`common.boxed_numbers`).
- A rest at the x of any chord means two voices (a held chord over a rest at its normal height), not only of a stemless one.
- Lyrics: a syllable going on in another font, touching ("[" + a phonetic sign + "]"), is one; an elision sign (U+203F, SMuFL
  U+E550-E552) joins its two neighbours (`ELISIONS`).
- Header: the end of a metronome mark's line in another style (a bold "pp") is no title; without a title over the music, the
  title pages' largest text, if 1.5 times any other (`title_page`). Clef `treble15ma`; caesura (`caesura`, `caesura-single`).

## Marks between two staves (found by the links' check)

- An articulation is read on the staff nearest to it, which over a piano's lower staff may be the upper one:
  `staff.marks_between_staves` gives it to the chord of the next staff it stands beside (centred on its head or stem, within
  1.6 sp of the head or the stem's tip), when it has no chord on its own staff or one clearly further off. Against three
  references of the Brahms piece: 79 marks missed -> 10. Left: dots as near a note of the upper staff as the stem under them.
- Two voices' chords at one x: a mark goes to the one whose notes are nearer (a fermata under the staff: the lower voice). A
  chord with a second has two columns of heads: a mark may be centred on either (`off_centre`).
- A fall-off's wavy line is several segments: the later ones continue the first (`'continued'`).
- Augmentation dots may stand 0.64 sp under their note (the lower one of a second, Finale): limit 0.7. An x head's stem
  starts up to 0.7 sp from its middle (Petaluma, MuseJazz): limit 0.8 for shaped heads.
- The least length of a stem is in its own staff's space (`split_verticals`; small piano staves).

## Letters and verses (composed letters, old Cyrillic fonts)

- Letters composed of several characters (`extract.join_accents`): a spacing accent drawn over a letter becomes its combining
  accent, a small parenthesis turned on its side over two letters their tie (U+0361); the spans touching such a letter are
  one text with it (they had been syllables of their own: "l", "˜", "ıu").
- Text fonts older than Unicode draw another alphabet under the codes of other characters: `fonts/data/text_fonts.toml`
  (CyrillicLasCC, Tambov: the letter for each character, by font name; `fonts/textfonts.py`), applied in `read_spans`. Letters
  not seen yet are missing: add them from the page.
- Another verse in a font of its own (another alphabet, a translation in italics): `texts.verse_rows`, right under a row of
  lyrics, its words under that row's. Italic rows of one or two words only once the score has longer ones in that font
  (`Conventions.verse_fonts`): else expressions ("unis.", "stagger breath").

## Rhythm (found with the voices' search: what looked like voices and wasn't)

- Italic digits inside a system, where the program numbers measures there too (`text_tuplets` False: Finale, Capella), are
  `maybe-tuplet`: a tuplet where they stand over the middle of a beam group of that many notes, else nothing as before.
- Whole notes over each other, some dotted and the others above or below them not: two voices (`split_by_dots`).
- Dots one above the other belong to two notes. A whole note never has the stem beside it. A chord drawn twice at one place
  with the same stem is one (`once`); with stems both ways, two voices.

## Speed (`scripts/timings.py`: seconds per stage, `--proof`, `--profile`)

- Reading is two thirds of a conversion, writing a sixth (with music21, writing took half). `common.page_drawings`
  (extracted once per page), the garbage collector off during `convert` (`without_gc`).
- The proof is mostly verovio's own time; pages are made PDF only when used (`proof.Pages`: two renderings of a score that
  hides staves). A 1200-measure, 10-part score: about 8 s, its proof 25 s, 440 MB of memory.

## Piano rhythms (learned with a vocal score's piano part)

- Beams from one staff to the other (`staff.cross_staff_beams`, before `layer_voices`): a beam between two staves with
  stems down to it from above and up from below is one group and one voice, on the staff with most of its chords; the
  others move there (`Note.home` = -1/1: the staff they are printed on), keep that staff's clef and accidentals, and are
  written with its `<staff>` (`PartWriter.chord`). Where they leave a gap in their own staff's voice it
  gets hidden rests. Confirmed by a reference (Wagner, Piano I m12-14).
- `common.voices_by_rhythm` (after `carry_over`: before it, notes over a Mensurstrich look overfull) checks the voices
  read from stems on the measure's length: two voices never sounding together and filling it between them are one; an
  overfull voice gives up its cross-staff beams to a third voice, or is split into stemless/stemmed or up/down, only if
  notes of both stand side by side.
- `score.other_voice_onset` aligns a voice on another's event at the same x (8 pt) only if no other note of its own voice is nearer to
  it (tight spacing had pushed notes on by half a beat); a voice of one whole-measure rest starts at the barline.
- Seconds side by side: the stem-up head is on the left. A stem-down head first means consecutive notes.
- Voice numbers in a braced part are 1-4 for the first staff, 5-8 for the second (`PartWriter.staff`): with numbers repeated from
  staff to staff MuseScore joins a note printed on the other staff to the wrong voice.
- Music painted over in white (a PDF annotation program's eraser) is read all the same: leaving it out was tried and
  removed, a quirk of one score (the owner's decision).
- A grace note's stem may be shorter than 1.5 sp (`small_stem`); a small head is never a normal chord's displaced note.

## Figured bass (learned with Capella continuo parts)

- Figures (`texts.figure_style`, `figured_bass`; before lyrics and expressions): small upright digits in a text font
  under a staff, on level rows stacked one text line apart (fingerings follow the noteheads), in the upper half of
  the gap below their staff (measure numbers over every staff sit in the lower half); a style with a letter under a
  staff is words. Accidentals in their rows are the music font's ACCID glyphs at a reduced size, attached to no note:
  they leave `by_staff` (they had warned "not attached to a note"). A staff with accidentals only (raised/lowered
  thirds): small, unattached, level with each other (2+ on the page) or at the depth of the score's figures (`Conventions.figure_depths`).
  The accidentals of a figure band are taken from every staff: one under a system's last staff may be nearer the next
  system and assigned there (read as musica ficta over a note of it: a wrong D flat).
  A slashed 6 is the digit with one short steep stroke drawn across it (`PageGraphic.strokes`, `read_page`).
- Columns (`figure_columns`): by x centre, figures top to bottom; an accidental before a digit is its prefix, after it
  its suffix, alone a figure of its own (prefix); two digits on one row are two columns ("343" set tight).
  `attach_figures`: a column goes to the last chord/rest starting at or before it; further ones over a held note get
  the fraction of the way to the next event (`Note.figures` / `Rest.figures`: [(fraction, figures)]).
- Writing: `<figured-bass>` elements before the note (`score.figure_times`: several columns over one note each get a
  `<duration>`, on a grid of the note's halves, quarters...). music21 (10.5) doesn't read them; its bundled musicxml.xsd wrongly requires `<extend>` in every `<figure>`
  (the LilyPond suite's 74a fails it too). The proof draws verovio's SMuFL figure accidentals (U+EA63-EA67) as
  Unicode (MuPDF lacks the music font). Not handled: figures above the staff, typed accidentals ('#', 'b'),
  continuation lines.
- LilyPond sets figures in its music font: time digits of a smaller size than the staff's (Emmentaler-13 under
  Emmentaler-16 staves), below their staff, with smaller accidentals (`music_figure_digits`: each a text for
  `figured_bass`, sized as drawn, half the em; put back when they make no figures).

## LilyPond backend: how the PDF encodes music

Seen: LilyPond 2.18 through Ghostscript (creator metadata "LilyPond"). Music font Emmentaler, one subset
per size (`Emmentaler-16`, `-13`...: `FONTS`, all `extra_fonts`).

- Ghostscript renumbers the characters in order of use, but the encoding's /Differences names each code
  with Emmentaler's glyph name (`noteheads.s2`, `clefs.G`...): `make_decode` maps names to SMuFL characters,
  so the profile is MuseScore's SMuFL one. An unmapped name comes out as `<name>` (an unknown glyph).
  Glyphs of ancient notation (`mensural`, `petrucci`... in the name) are the editor's display of the
  original (incipit clefs, mensuration signs over the staff): decoded to '' and dropped.
- Time-signature digits have their origin at the baseline (`TIME_DIGIT_DY=1`).
- The '8' of a treble-8 clef is a small italic text digit (CenturySchL-Ital in 2.18): read as a `CLEF8`
  glyph through `TEXT_SYMBOLS`, limited to LilyPond's italic fonts. The '3/2' over a mensuration sign is
  a text span of stacked digits: dropped (`stacked_digits`).
- Measure numbers are upright digits at the start of a system above its top staff (a general rule in
  `vector`; it also removed stray texts in other scores).
- Incipits sit up to ~0.6 sp off their staff's height (`split_incipits` allows a staff space). The voices'
  ranges (ambitus: heads and accidentals before the opening clef) are dropped.
- Neomensural notes (a modern edition's `noteheads.sM1neomensural` breve, `[ud][rl]?M2neomensural` longa with its stem:
  a final note) are read: `[names]` is looked up before the ancient-notation rule (`emmentaler.ANCIENT`), which still
  drops mensural/petrucci glyphs (incipits). The longa is SMuFL `mensuralWhiteLonga` (U+E95D), notehead value
  `longa` (16 quarters). Its missing note had made the last measure look empty, dropped with its final barline.
- The ambitus is two heads joined by a thin line at the same x on every staff: no barline between the staff start
  and the clef after an ambitus (`ambitus_clef`; the line had made an empty first measure, and, as the thinnest
  barline, every real barline heavy). Two lines of one bracket (a thick one and a thin one beside it) are one group.
- Musica ficta: an accidental centred above a note (higher than the chord's top head, its origin over 1 sp above the
  head's centre: 1.48 sp over a half note with its stem up) is that note's only (`Note.ficta`: not carried through the measure). Written as an ordinary `<accidental>`, not
  `<accidental-mark>`.
- Ligature brackets (square brackets over notes) are not read.
- Lyrics: LilyPond keeps a minimum space between words (0.173 em, many at that floor) and leaves the hyphen out
  between syllables too close for one (0.03-0.15 em): two syllables of a row nearer than `LYRIC_WORD_SPACE` (0.16 em,
  `lilypond.LILYPOND`) with no hyphen drawn are one word. Not MuseScore (words as close as pieces). A piece at the
  floor (0.172 em) stays a word of its own.
- A staff may be left blank (no rest) in a system's last measure while the others play: `build` keeps that
  measure as an invisible measure rest. Only a space after the last barline that is blank in every staff is a
  cautionary key/time area (no measure). Dropping it had shifted that part's measures, and with them its
  breaks, so every later system was rendered with an extra one-measure system.
- A measure number at a system's start sits left of the staff, like a label: digits above a system's top staff
  are never a label (they had made "20 Sopran 1"). A label naming a group of parts ("Sopran" in a chorale
  over "Sopran 1"/"Sopran 2") is the first of them that keeps the staff order (`assign_parts`).

## Writing MusicXML (`score.py`, `musicxml.py`)

- music21 wrote the files until 2026-12-14; now it only reads them in the tests and `scripts/compare.py` (development
  dependency). Writing decides nothing musical: what isn't printed comes from `score.make_score`.
- Output: `.mxl` by default (CLI), plain `.musicxml` when the name says so (`musicxml.save`; `write_mxl`: fixed entry dates).
  No date, part ids P1, P2...: the same score gives the same bytes. Regression diffs and the tests use `.musicxml`.
- Accidentals are written where the PDF prints one (`Note.acc`), and only there. (music21 worked them out by its own rules:
  of 9000 printed, 600 cautionary ones were lost and 500 added; now they equal the references' in nearly every score.)
- Beams are written from the PDF polygons (start/continue/stop/partial hooks). Overfull measures stay as they are.
- `<divisions>`: the least number making every duration of the part whole (`part_divisions`). A value no single note
  can write gets no `<type>`.
- Numbers of slurs, wedges and dashed lines are given once the part is written (`SpanNumbers`), since an end may stand in a
  voice written before its start's: two open at a time in the file never share a number.
- Marks (`Mark`) stand before the first voice's event that starts with them; hairpins, dashed lines and marks between two
  notes come after the staff's voices, in order of time, placed with <backup>/<forward> (hairpins often start mid-note).
- Tempo marks are system marks: `score.tempo_on_top` keeps each once, in the top part (a mark in another part is shown
  again by MuseScore). A tempo text ("Joyfully") is a direction of its own before the metronome's,
  `placement="above" system="only-top"`: in one direction with the metronome, MuseScore and verovio carry the words over to
  the next metronome mark. Metric modulations ("(h = h.)") play at the tempo they give. The proof moves tempo marks of a
  hidden top staff to the top visible part (verovio drops them) and draws verovio's SMuFL metronome notes as Unicode notes.
- Dynamics and hairpins carry an explicit `placement` ('above'/'below' relative to the staff they are
  assigned to; backends pass it as the 3rd/4th tuple element). Without it MuseScore uses its own default.
  A dynamic after a measure's last note gets a time interpolated from x, like hairpin ends.
- No `spread` on a `<wedge>`: MuseScore 4.7 reads a start's `spread="0"` as the hairpin height and draws a flat line.
- Page size, margins and staff size go in `<defaults>` (`common.page_layout`), in tenths of
  the PDF's staff space. Without them MuseScore uses its own defaults (Letter, 7 mm staves).
- `<credit-type>` (title/composer/arranger): MuseScore needs it to recognise the header fields.
- Ties are per note within chords, and a tied-over note keeps the accidental of the note it is tied from.
  But an arc to a note on the same staff position with a printed accidental giving another pitch is a
  slur, not a tie (`untie_pitch_changes`, run at the start of `make_score`).
- Fermatas: `type="upright"` or `"inverted"` (below the note) from the glyph ('fermata', 'fermata-below').
- Voices: chords/rests carry a `voice` (`common.voice_of`). Accidentals are spelled in x order over all voices
  (`score.spell`). A later voice starting late or pausing is padded with hidden rests (`print-object="no"`,
  `score.fill_gaps`), its events placed at the main (fullest) voice's onset at the same x; `fix_ties`, tie matching and
  `resolve_open_arcs` work per voice, with a fallback to another voice (a tie may go from one Finale layer to the other).
- Dashed lines are `<words>` then `<dashes>` in one direction, as MuseScore exports text lines. music21 reads such a start
  back onto the next note, so re-parsed start measures can look one measure late; the XML positions are right.
- `scripts/same_score.py A B` (files or folders, e.g. `tests/regress/base tests/regress/new`): do two MusicXML files say the
  same, whatever the order of the elements, the divisions and the ids? For changes to the writer.

## Known limits / next steps

- Encore: three scores seen, none with a reference (checked on the proof, the development score against the old
  reader's output).
- Percussion: the instrument of each line of a multi-line percussion staff (drum set) is not named (positions are
  written as display steps). Notehead shapes are read only where the tables give them.
- All: segno/coda, D.C./D.S., ottava lines and chord
  symbols are not handled. MuseScore: SMuFL brace glyphs
  join systems but don't make braced parts (no `BRACE_HEIGHT`). Slurs from one staff to another are dropped (warning).
- Finale: only one score seen (no slurs, tuplets, hairpins or key changes in it). Two stemless notes in
  two voices at one x come out as a chord. A third layer becomes voice 1 or 2. Header texts other than
  title/subtitle/composer/lyricist/arranger (movement title, part name, footer) are not written.

## Conventions

- The repo is git-initialised. Commit only when the owner asks.
- Output safety: `convert` refuses to replace a file ungrave didn't write (`ours`: `<software>ungrave` in the
  MusicXML encoding, `creator` of a proof PDF) unless `overwrite`/`--force`. The default output `X.mxl` is
  exactly a reference's name: in `tests/`, convert to `.musicxml` or elsewhere.
- Be conservative about new features that a single test score calls for: a quirk of one PDF (how it was edited, annotated
  or put together) is not a reason to add code; leave it as a known limit. If it is doubtful that a change is generally
  useful, ask the owner before making it (example: leaving out passages painted over in white, added then removed).
- Keep fixes general: no score-specific hacks. Each change must keep the reference score's output
  unchanged except for the intended difference.
