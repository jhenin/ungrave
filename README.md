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
- `lyric 'x' placed Npt from its note`: a syllable printed far from any note; check its placement.

To compare the result with the PDF visually: `python scripts/render.py out.musicxml`.
To see what the converter reads on one staff: `python scripts/inspect_staff.py score.pdf PAGE SYSTEM STAFF`.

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

## Adding a backend

Add a module in `src/pdf2musicxml/` that provides `detect(doc) -> bool` (given a PyMuPDF
document) and `convert(src, dst, first_page, last_page) -> list[str]` (the warnings). Then
register it in `BACKENDS` in `__init__.py`. Much of `encore.py` is not specific to Encore and is
the natural starting point to factor out: staff, system and measure assembly, beams, ties,
lyric alignment, hairpins and MusicXML output.
