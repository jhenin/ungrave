# pdf2musicxml

Converts **vector** PDF scores to MusicXML by reading the music-font glyphs and vector paths
directly (PyMuPDF). There is deliberately **no OCR or rasterization**; that is the point of the
project. Output goes through music21. One backend per source program; only `encore` exists so far,
and the owner wants to add other sources later.

## Layout

- `src/pdf2musicxml/__init__.py`: `BACKENDS` registry, `detect()`, `convert()` dispatch.
- `src/pdf2musicxml/encore.py`: the Encore backend (everything else lives here for now).
- `src/pdf2musicxml/cli.py`: `pdf2musicxml score.pdf [-o out] [-p 1-3] [-s encore]`.
- `scripts/render.py`: verovio render of a MusicXML file to SVG/PNG pages (needs inkscape for PNG).
- `scripts/inspect_staff.py`: dumps chords, rests, leftover glyphs and beams for one staff.

Environment: `.venv` made with uv, package installed in editable mode with the `[render]` extra.
Run things with `.venv/bin/python`, `.venv/bin/pdf2musicxml`.

## Reference score and verification loop

The development PDF is *not* in the repo (copyrighted; `*.pdf` and `*.musicxml` are gitignored).
It is an Encore 2012 SATB score, 8 pages, 114 measures.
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

## music21 gotchas

- Write with `makeNotation=False`. Otherwise music21 re-beams, and it splits overfull measures
  (Encore allows them; the reference score's last measure is 5/8 in 4/8). Accidental display and
  tuplet brackets are therefore made explicitly (`makeAccidentals`, `makeTupletBrackets`).
- Beams are written explicitly from the PDF polygons (start/continue/stop/partial hooks).
- Hairpins are anchored with `spanner.SpannerAnchor` at time offsets interpolated from x-positions,
  because they often start mid-note.
- `<credit-type>` (title/composer/arranger) is added to the written XML afterwards by string
  editing, since music21 doesn't emit it; MuseScore needs it to recognise the header fields.
- Ties are per note within chords, and a tied-over note keeps the accidental of the note it is tied from.

## Known limits / next steps

- Assumes exactly 4 staves per system (SATB names, 3rd staff treble-8) and one voice per staff.
  The PDF has S/C/T/B staff labels that could be read instead.
- Tolerances are absolute, fitted to a 16pt staff; they should be scaled to the staff spacing.
- Unknown glyphs are ignored without a warning. Add a warning (biggest risk on a new PDF).
- Slurs were deliberately not output (the reference score has none). Repeats/voltas, segno/coda,
  clef changes within a staff, grace notes, ottava lines and chord symbols are not handled.
- When adding a non-Encore backend, factor the program-independent parts out of `encore.py`
  (measure assembly, beams→durations, ties, lyric DP, hairpins, music21 output).

## Conventions

- The repo is git-initialised. Commit only when the owner asks.
- Keep fixes general: no score-specific hacks. Each change must keep the reference score's output
  unchanged except for the intended difference.
