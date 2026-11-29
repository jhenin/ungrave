# pdf2musicxml

Convert vector PDF scores to **MusicXML** without optical recognition.

PDFs exported from notation programs are vector files. Notes, clefs and accidentals are
characters of an embedded music font placed at exact coordinates, and staff lines, stems, beams,
ties and hairpins are vector paths. This tool reads those glyphs and paths directly, with PyMuPDF,
and rebuilds the notation from them. Nothing is rasterized. Pitches come exactly from staff
positions, and rhythms from notehead types, beams, flags, dots and tuplet numbers. The result is
written through music21.

Each source program has its own backend, because every program draws differently. Currently supported:

| backend     | source program | how it is recognised |
|-------------|----------------|----------------------|
| `encore`    | Encore | a music font with the Sonata character mapping that draws the staff lines as glyphs |
| `musescore` | MuseScore 4 | creator metadata, or a SMuFL music font (Leland, Bravura) with vector staff lines |
| `finale`    | Finale | Finale creator or a `.musx`/`.mus` title, and Maestro noteheads |
| `sibelius`  | Sibelius (7.5 and 2022+) | the Opus / OpusStd music font |
| `capella`   | Capella | a `.cap`/`.capx` title, or Capella as creator or producer |

The backend is detected automatically from the PDF, or chosen with `--source`. The PDF must come
straight from the notation program (exported, or printed to a PDF printer). A scanned score has no
glyphs to read.

## Install

```sh
pip install -e .            # or: uv pip install -e .
pip install -e '.[render]'  # optional: verovio, for scripts/render.py
```

## Use

```sh
pdf2musicxml score.pdf                    # writes score.musicxml
pdf2musicxml score.pdf -o out.musicxml -p 1-2
pdf2musicxml score.pdf --source finale
python -m pdf2musicxml score.pdf
```

With `-p`, the whole PDF is still read (for time signatures, part names and ties across pages),
but only the requested pages are written.

Warnings are printed to stderr. Read them, because they are the converter's self-checks:

- `mN: duration X != Y`: the notes in a measure don't add up to the time signature. This usually
  means a misread rhythm or an unknown glyph. It can also be in the source itself: Encore allows
  overfull measures, and some scores end with a shortened last measure.
- `unmatched arc`: a curve that could not be matched to notes as a tie or slur.
- `unknown glyph U+XXXX`: a music-font symbol the converter does not know, which is ignored.
- `lyric 'x' placed Npt from its note`: a syllable printed far from any note; check its placement.
- `N staves instead of M ...`: a system with hidden staves whose parts could not be identified.

Helper scripts:

- `python scripts/render.py out.musicxml`: renders the result to SVG/PNG pages with verovio
  (PNG needs inkscape), to compare it visually with the PDF.
- `python scripts/inspect_staff.py score.pdf PAGE SYSTEM STAFF [X0 X1]`: shows what the converter
  reads on one staff (chords with their voices, rests, beams, and glyphs left over).
- `python scripts/compare.py out.musicxml ref.mxl`: compares the result note by note with a
  reference MusicXML or `.mxl` file (for example the one the PDF was exported from).

## What is converted

The four vector backends (MuseScore, Finale, Sibelius, Capella) share one reading pipeline; Encore
reads its glyph-drawn staves and stems itself and shares the rest.

- Staves, systems and barlines (single, double, final); any number of staves per system
- Part names and abbreviations from the staff labels. Systems that hide empty staves are matched to
  the parts by their labels, or else by clef and pitch range
- Staff groups: brackets and square brackets become part groups; braced staves (piano) become one
  part with several staves
- Clefs (treble, treble-8, bass, bass-8, C clefs), key signatures (including changes after a
  barline), time signatures (numbers, common and cut time, additive numerators such as 2+3+2/8)
- Notes and chords, accidentals (double ones too), dots, rests (whole-measure rests too); rhythm
  from beams, flags and tuplet numbers; beaming is written as printed
- Several voices on a staff (Finale layers, Sibelius and Capella voices), including voices that
  enter or leave mid-measure
- Ties (per note within chords, across system breaks, between voices) and slurs
- Lyrics with hyphenation and several verses
- Dynamics, hairpins, articulations (accent, staccato, staccatissimo, tenuto, marcato), fermatas,
  breath marks, with their placement above or below the staff
- Text expressions, dashed text lines ("rit. - - -"), rehearsal marks, metronome marks
- Title, subtitle, composer, lyricist and arranger from the page-1 header
- Page size, margins and staff size, so that the result opens with a layout close to the PDF

## Testing

```sh
python -m pytest -q tests     # or: python -m unittest discover tests
```

Each test converts a PDF in `tests/` and compares the result with the MusicXML file the PDF was
exported from: every measure must match, apart from listed known differences (each with its
reason; most are quirks of the reference export), and the warnings must be the expected ones.
Fermatas, text lines, staff groups and the title are checked too. A test is skipped when its PDF
is absent.

| reference score | backend | staves | measures |
|-----------------|---------|--------|----------|
| Schütz, *Die mit Tränen säen werden* | MuseScore 4.7 | SSATB | 107 |
| Vivaldi, *Dixit Dominus* RV 595, I | Finale 27 | 11 parts on 12 staves | 58 |
| Brahms, *Neue Liebeslieder* op. 65 no. 15 | Sibelius 7.5 | SATB + piano four hands | 26 |
| the same piece, *Zum Schluss* | Capella | SATB + piano four hands | 26 |

The Encore backend has no freely distributable reference score yet.

## Current limits

- Not handled: repeats and voltas, segno and coda, clef changes inside a staff, grace and cue
  notes, ottava lines, chord symbols, multi-measure rests, lyric extender lines.
- Slurs from one staff to another are dropped (with a warning). A dashed text line continued across
  a system break becomes two lines.
- Tempo values that aren't printed (playback tempo) can't be recovered.
- Each backend has been tested on one or two scores. Glyphs and layouts those scores don't use may
  be misread: watch the warnings.
- Encore: one voice per staff; slurs are not written. Its tolerances scale with the staff size but
  were fitted to one score.
- MuseScore: one voice per staff, and SMuFL brace glyphs don't make braced (piano) parts yet.
  MuseScore 3 PDFs are untested.
- Finale: two stemless notes in two voices at one place come out as a chord; a third layer becomes
  voice 1 or 2.

## How it works, and adding a backend

- `src/pdf2musicxml/__init__.py`: the `BACKENDS` registry, `detect()` and `convert()`.
- `vector.py`: the reading pipeline for PDFs with vector staff lines, stems and barlines and a music
  font. A backend describes its program with a font profile (`vector.profile(...)`): glyph tables
  (noteheads, rests, clefs, accidentals...), how characters are decoded, and hooks for the program's
  habits (how stems and barlines are told apart, how voices are assigned, where dynamics sit...).
  `vector.BASE` lists every attribute with its default.
- `musescore.py`, `finale.py`, `sibelius.py`, `capella.py`: thin backends, each a profile plus
  `detect` and `convert`.
- `encore.py`: Encore draws staff lines, stems and barlines as glyphs, so it finds them itself, then
  uses the shared parts.
- `common.py`: what doesn't depend on the program: measure assembly, beams, tuplets, lyric
  alignment, ties, hairpins, voices, and the music21/MusicXML output.

A new backend is a module that provides `detect(doc) -> bool` (given a PyMuPDF document) and
`convert(src, dst, first_page, last_page) -> list[str]` (the warnings), registered in `BACKENDS`.
For a program that draws its staves as vector lines, this is usually a profile for `vector` and
`convert = vector.convert(..., fnt=PROFILE)`.

## License

pdf2musicxml is free software, released under the GNU General Public License, version 3 or
(at your option) any later version. See [LICENSE](LICENSE).

## Credits

The reference scores in `tests/` come from the
[Choral Public Domain Library](https://www.cpdl.org) and are distributed under the
[CPDL license](https://www.cpdl.org/wiki/index.php/ChoralWiki:CPDL):

- Heinrich Schütz, *Die mit Tränen säen werden* (SWV 378), typeset by Oscar Smith (2019), from its
  [CPDL page](https://www.cpdl.org/wiki/index.php/Die_mit_Tr%C3%A4nen_s%C3%A4en_werden_mit_Freuden_ernten,_SWV_378_(Heinrich_Sch%C3%BCtz)).
- Antonio Vivaldi, *Dixit Dominus* RV 595, first movement, typeset by jamc.
- Johannes Brahms, *Neue Liebeslieder* op. 65 no. 15, *Zum Schluss*, in two engravings: one made
  with Sibelius, and one with Capella from James Gibb editions.
