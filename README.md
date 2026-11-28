# pdf2musicxml

Convert vector PDF scores to **MusicXML** without optical recognition.

PDFs exported from notation programs are vector files. Notes, clefs and accidentals are
characters of an embedded music font placed at exact coordinates, and beams, ties and hairpins
are vector paths. This tool reads those glyphs and paths directly, with PyMuPDF, and rebuilds
the notation from them. Pitches come exactly from staff positions, and rhythms from notehead
types, beams, flags, dots and tuplet numerals.

Each source program has its own backend, because every program draws differently. Currently supported:

| backend  | source                                                             |
|----------|--------------------------------------------------------------------|
| `encore` | Encore (embedded music font with the Sonata character mapping)    |
| `musescore` | MuseScore 4 (SMuFL music font such as Leland or Bravura; staff lines, stems and barlines drawn as vector lines) |

The backend is detected automatically from the PDF, or chosen with `--source`.

## Install

```sh
pip install -e .            # or: uv pip install -e .
pip install -e '.[render]'  # optional: verovio, for scripts/render.py
```

## Use

```sh
pdf2musicxml score.pdf                    # writes score.musicxml
pdf2musicxml score.pdf -o out.musicxml -p 1-2
pdf2musicxml score.pdf --source encore
python -m pdf2musicxml score.pdf
```

Warnings are printed to stderr. Read them, because they are the converter's self-checks:

- `mN: duration X != Y`: the notes in a measure don't add up to the time signature. This usually
  means a misread rhythm or an unknown glyph. It can also be in the source itself: Encore allows
  overfull measures.
- `unmatched arc`: a curve that could not be matched as a tie.
- `unknown glyph U+XXXX` (MuseScore): a music-font symbol the converter does not know, which is ignored.
- `lyric 'x' placed Npt from its note`: a syllable printed far from any note; check its placement.

To compare the result with the PDF visually: `python scripts/render.py out.musicxml`.
To see what the converter reads on one staff: `python scripts/inspect_staff.py score.pdf PAGE SYSTEM STAFF`.
To compare the result with a reference score note by note: `python scripts/compare.py out.musicxml ref.mxl`.

Tests: `python -m unittest discover tests`. They convert `tests/Schütz die mit Tränen.pdf`
(a MuseScore export) and compare the result with the `.mxl` it was exported from. If those files
are absent, the test is skipped.

## Encore backend: what is converted

- Staves, systems, barlines (including the final barline), the bracket and barlines that run through the group
- Clefs (treble, treble-8, bass), key signatures (including changes mid-line), time signatures
- Notes and chords, accidentals (carried through ties and within the measure), dots, rests
- Rhythm from beams (slanted or flat, with partial beams), flags, tuplets (3, 5); beaming is written explicitly
- Ties, including within chords and across systems
- Lyrics: matched to notes in left-to-right order, with hyphenation and several verses
- Dynamics (pp…ff, sf), hairpins, accents, tenuto marks, fermatas, breath marks, fall-off glissandos
- Text expressions (including boxed text), title, composer and arranger from the page-1 header

## Encore backend: current assumptions and limits

Developed and tested on one score (SATB, 8 pages).

- Exactly 4 staves per system, named Soprano/Contralto/Tenor/Bass; the third staff is treble-8.
- One voice per staff.
- Only glyphs that occur in that score are tested. Sharps, whole notes, whole rests and double
  flats follow the standard Sonata mapping but are untested. C clefs are not supported.
- Distance tolerances are absolute and fitted to a 16pt staff (4pt between lines); they are not
  yet scaled to the staff size.
- Not handled: slurs, repeats and voltas, segno and coda, clef changes inside a staff, grace notes,
  ottava lines, chord symbols.
- Unknown glyphs are ignored without a warning.

## MuseScore backend: what is converted

- Any number of staves per system, with part names and abbreviations from the staff labels;
  systems with hidden (empty) staves are matched to parts through their labels
- Staves, systems and barlines (single, double, final), the bracket
- Clefs (treble, treble-8, bass, bass-8, C clefs), key signatures (including changes after a barline),
  time signatures (numbers, common and cut time)
- Notes and chords, accidentals, dots, rests (whole-measure rests too), rhythm from beams, flags and tuplet numbers
- Ties and slurs, including across system breaks
- Lyrics with hyphenation (drawn hyphens) and several verses
- Dynamics, hairpins, articulations (accent, staccato, staccatissimo, tenuto, marcato), fermatas, breath marks
- Text expressions, rehearsal marks, metronome marks
- Title, subtitle, composer and lyricist from the page-1 header
- With `-p`, the whole PDF is still read (for the time signature, part names and ties), but only
  the requested pages are written

Tested on one score: Schütz, *Die mit Tränen säen werden* (SSATB, 6 pages, 107 measures). Its
conversion is identical to the original score in notes, rests, rhythms, ties, slurs, lyrics,
signatures, barlines, rehearsal and metronome marks.

## MuseScore backend: current assumptions and limits

- One voice per staff, and one staff per part (no piano grand staves yet)
- Not handled (a warning is printed): clef changes inside a staff, grace and cue notes, unknown
  glyphs. Not handled: repeats and voltas, segno and coda, multi-measure rests, ottava lines,
  chord symbols, lyric extender lines
- Dynamics and hairpins are given to the nearest staff. This is untested, because the test score has none.
- Untested: hidden staves, tuplets, flags beyond the eighth, dynamics, MuseScore 3 PDFs

## Adding a backend

Add a module in `src/pdf2musicxml/` that provides `detect(doc) -> bool` (given a PyMuPDF
document) and `convert(src, dst, first_page, last_page) -> list[str]` (the warnings). Then
register it in `BACKENDS` in `__init__.py`. The parts that do not depend on the program are in
`common.py`: measure assembly (`build`), beam types, tuplets, lyric alignment, ties, hairpins and
the music21/MusicXML output. A backend parses each page into per-staff dicts (see `build`) and
hands them over.

## License

pdf2musicxml is free software, released under the GNU General Public License, version 3 or
(at your option) any later version. See [LICENSE](LICENSE).

## Credits

The test score `tests/Schütz die mit Tränen.mxl` is Heinrich Schütz, *Die mit Tränen säen werden*
(SWV 378), typeset by Oscar Smith (2019). It comes from its
[page on the Choral Public Domain Library](https://www.cpdl.org/wiki/index.php/Die_mit_Tr%C3%A4nen_s%C3%A4en_werden_mit_Freuden_ernten,_SWV_378_(Heinrich_Sch%C3%BCtz))
and is distributed under the
[CPDL license](https://www.cpdl.org/wiki/index.php/ChoralWiki:CPDL).
