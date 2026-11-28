# pdf2musicxml

Converts **vector** PDF scores to MusicXML by reading the music-font glyphs and vector paths
directly (PyMuPDF). There is deliberately **no OCR or rasterization**; that is the point of the
project. Output goes through music21. One backend per source program: `encore` and `musescore`
so far, and the owner wants to add other sources later.

## Layout

- `src/pdf2musicxml/__init__.py`: `BACKENDS` registry, `detect()`, `convert()` dispatch.
- `src/pdf2musicxml/common.py`: program-independent parts: `Note`/`Staff`/`Beam`, `build` (measure
  assembly from per-staff dicts), beam types, tuplets, lyric DP, hairpins, `fix_ties`, `to_music21`,
  `write_musicxml` (credits). Tolerances there are Encore's; functions taking `u` scale them (u = staff space/4).
- `src/pdf2musicxml/encore.py`: the Encore backend.
- `src/pdf2musicxml/musescore.py`: the MuseScore backend.
- `src/pdf2musicxml/cli.py`: `pdf2musicxml score.pdf [-o out] [-p 1-3] [-s encore|musescore]`.
- `scripts/render.py`: verovio render of a MusicXML file to SVG/PNG pages (needs inkscape for PNG).
- `scripts/inspect_staff.py`: dumps chords, rests, leftover glyphs and beams for one staff (either backend).
- `scripts/compare.py`: note-by-note comparison of a conversion with a reference MusicXML/.mxl.
- `tests/test_musescore.py`: `python -m unittest discover tests` (pytest isn't installed).

Environment: `.venv` made with uv, package installed in editable mode with the `[render]` extra.
Run things with `.venv/bin/python`, `.venv/bin/pdf2musicxml`.

## Reference scores and verification loop

MuseScore: `tests/Schütz die mit Tränen.pdf` with the `.mxl` it was exported from (SSATB, 6 pages,
107 measures). The PDF is gitignored (`*.pdf`). The expected warnings are only the `header:` line,
and `scripts/compare.py out.musicxml "tests/Schütz die mit Tränen.mxl"` must report 0/535
measures differing (the unit test checks both). Encore has no ground truth, so it is checked by diffing against
the previous output.

Encore:

The development PDF is *not* in the repo (copyrighted; `*.pdf` and `*.musicxml` are gitignored).
It is an Encore 2012 SATB score, 8 pages, 114 measures; its local path is in `CLAUDE.local.md`
(gitignored).
The expected warnings for it are exactly: the 4 parts' m114 `duration 5/2 != 2` (overfull in
the source; keep as is), a handful of `lyric ... placed ~30-50pt from its note` (checked, they are
right), and the `header:` line.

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

## Encore backend: how the PDF encodes music (learned the hard way)

Coordinates are PDF points, y grows downward, on a 16pt staff: 4pt between lines, 2pt per diatonic step.

- Music font: the font holding the `=` glyphs (staff-line segments; glyph origin = bottom staff line).
  Pitch = round((yb - y)/2) steps above the bottom line. Bottom line is E4 (treble), E3 (treble-8,
  assumed for the 3rd staff), or G2 (bass).
- Sonata mapping as seen so far:
  - `œ` black notehead for stems down, `ˆ` black notehead for stems up; `˙` half; `w` whole (untested).
  - `»` stem segments going down; `«` stem segments going up. Up-stem glyphs share the notehead
    origin, but the stem itself is about +5.3pt to the right, which is where up-stem beams attach.
  - Flags: `j`/`J` eighth, `k`/`K` sixteenth (lowercase = stem up); flag origin = notehead origin.
  - Rests: `Ó` half (also a whole-measure rest in 4/8), `Œ` quarter, `‰` eighth, `≈` 16th, `®` 32nd.
  - Accidentals: `b`, `n`, `#`. Clefs: `&` treble, `?` bass. `l` is a barline segment (repeated down
    the whole system), and `[`/`¬`/`L` form the system bracket.
  - Dynamics: `π` pp, `p`, `F` mf, `f`, `ƒ` ff, `S` sf. Articulations: `>` accent, `_` tenuto,
    `U` fermata, `,` breath mark.
  - `£` = tuplet 3, `∞` = tuplet 5. The `,` glyphs next to a tuplet numeral belong to it, not breath marks.
  - `g` = a wavy-line segment (glissando/fall-off), `”` = final-barline piece.
- Beams are filled black paths: slanted ones are polygons (`l` items), horizontal ones are plain
  rects (`re`, height ~2). Lyric extension lines are thinner rects (~1pt) and must not count as beams.
  Tie bodies are also filled rects, but they coincide with a stroked curve.
- Ties/slurs: each arc is drawn as two halves, each stroked twice. Merge overlapping or touching
  pieces, then match the arc to the notes in the nearest staff.
- Hairpins: two separate stroked line paths sharing an end point (the tip). Like dynamics, a
  hairpin or dynamic printed between two staves belongs to the staff **below** it.
- Text: lyrics are size 9–11 text in the band 4–40pt below a staff. Classify them for the whole page
  *before* treating leftover text as expressions; otherwise bass lyrics get claimed by the next
  system. Encore sometimes places a syllable 30–50pt off its note, so lyrics are aligned with an
  order-preserving DP, not by nearest note. Boxed text (e.g. "Misterioso") is an expression.
  The title, composer (right) and arranger ("Arr.:") come from the page-1 header.
- Key changes mid-system: free-standing accidentals just after a barline. A key signature after the
  last barline of a system is a cautionary one; the empty "measure" it creates is skipped.
- The final barline uses other glyphs; the staff end is used as the closing barline.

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
  A slur and a tie can both join the same two notes. Arcs running off a system end are resolved
  across the break (`open_arcs` / `pending_cont` → tie if same pitch on the next chord, else slur).
- Lyrics: one span per syllable, but PyMuPDF sometimes merges adjacent syllables into one span
  ("denund", "ben,und"). They are split at character gaps > 0.04 em. A '-' typed inside a syllable
  ("Trä-") is kept as text, as MuseScore stores it.
- Header: title = largest text (lines joined), subtitle = other centred text, composer = right-hand
  block, lyricist = left. The footer is the text below the last staff's lyrics. Rehearsal marks are boxed bold text.
  Measure numbers are italic digits.
- Courtesy time signatures: `build` emits `<time>` on change (`time_on_change`), because MuseScore doesn't
  repeat the time signature at system starts.

## music21 gotchas

- Write with `makeNotation=False`. Otherwise music21 re-beams, and it splits overfull measures
  (Encore allows them; the reference score's last measure is 5/8 in 4/8). Accidental display and
  tuplet brackets are therefore made explicitly (`makeAccidentals`, `makeTupletBrackets`).
- Beams are written explicitly from the PDF polygons (start/continue/stop/partial hooks).
- Dynamics and hairpins carry an explicit `placement` ('above'/'below' relative to the staff they are
  assigned to; backends pass it as the 3rd/4th tuple element). Without it MuseScore uses its own default.
  A dynamic after a measure's last note gets a time offset interpolated from x, like hairpin ends.
- `write_musicxml` strips `spread` from `<wedge>`: MuseScore 4.7 reads the crescendo start's `spread="0"`
  as the hairpin height and draws a flat line.
- Hairpins are anchored with `spanner.SpannerAnchor` at time offsets interpolated from x-positions,
  because they often start mid-note.
- Page size, margins and staff size go in `<defaults>` (`page_layout` → `layout.ScoreLayout`), in tenths of
  the PDF's staff space. Without them MuseScore uses its own defaults (Letter, 7 mm staves).
- `<credit-type>` (title/composer/arranger) is added to the written XML afterwards by string
  editing, since music21 doesn't emit it; MuseScore needs it to recognise the header fields.
- Ties are per note within chords, and a tied-over note keeps the accidental of the note it is tied from.

## Known limits / next steps

- Encore: assumes exactly 4 staves per system (SATB names, 3rd staff treble-8) and one voice per staff.
  The PDF has S/C/T/B staff labels that could be read instead (the MuseScore backend does).
- Encore: tolerances are absolute, fitted to a 16pt staff; they should be scaled to the staff spacing.
- Encore: unknown glyphs are ignored without a warning (MuseScore warns).
- Encore: slurs are deliberately not output (`to_music21(slurs=False)`, the reference score has none).
- Encore: `-p` starting after page 1 crashes (no time signature known yet). MuseScore avoids this by reading all pages and then filtering; Encore could do the same.
- Both: repeats/voltas, segno/coda, clef changes within a staff, grace notes, ottava lines and chord
  symbols are not handled. MuseScore: one voice and one staff per part. Hidden-staff handling
  (`assign_parts`/`fill_hidden`), tuplets and dynamics are untested.

## Conventions

- The repo is git-initialised. Commit only when the owner asks.
- Keep fixes general: no score-specific hacks. Each change must keep the reference score's output
  unchanged except for the intended difference.
