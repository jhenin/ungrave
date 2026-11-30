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

`python -m ungrave score.pdf` runs the converter from the source tree.

## Helper scripts

- `ungrave score.pdf --proof` (a user option, but the first thing to look at): `score.proof.pdf` shows each
  source page with the warnings marked, next to the result rendered by verovio.
- `python scripts/render.py out.musicxml`: renders the result to SVG/PNG pages with verovio
  (PNG needs inkscape).
- `python scripts/inspect_staff.py score.pdf PAGE SYSTEM STAFF [X0 X1]`: shows what the converter
  reads on one staff (chords with their voices, rests, beams, and glyphs left over).
- `python scripts/compare.py out.musicxml ref.mxl [--no-lyrics]`: compares the result note by note with a
  reference MusicXML or `.mxl` file (for example the one the PDF was exported from); `--no-lyrics` for a
  reference exported without its lyrics.

## Testing

```sh
python -m pytest -q tests     # or, without pytest: python -m unittest discover tests
```

Each test converts a PDF in `tests/` and compares the result with the MusicXML file the PDF was
exported from: every measure must match, apart from listed known differences (each with its
reason; most are quirks of the reference export), and the warnings must be the expected ones.
Fermatas, text lines, staff groups and the title are checked too. A test is skipped when its PDF
is absent. Every `X.pdf` + `X.mxl` pair in `tests/private/` (not versioned) gets a test too; an
optional `X.json` beside it sets that test's attributes (`BACKEND`, `KNOWN` as `[part, measure]`
pairs, `KNOWN_WARNINGS`...), with the reasons in a `"why"` entry.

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
After a change, check that the other scores' outputs are unchanged apart from the intended
difference.

## How it works

Each source program has its own backend, because every program draws slightly differently.

- `src/ungrave/__init__.py`: the `BACKENDS` registry, `detect()` and `convert()`.
- `vector.py`: the reading pipeline for PDFs with vector staff lines, stems and barlines and a music
  font, shared by the MuseScore, Finale, Sibelius, Capella and LilyPond backends. A backend describes its
  program with a font profile (`vector.profile(...)`): glyph tables (noteheads, rests, clefs,
  accidentals...), how characters are decoded, and hooks for the program's habits (how stems and
  barlines are told apart, how voices are assigned, where dynamics sit...). `vector.BASE` lists
  every attribute with its default.
- `musescore.py`, `finale.py`, `sibelius.py`, `capella.py`, `lilypond.py`: thin backends, each a profile plus
  `detect` and `convert`.
- `encore.py`: Encore draws staff lines, stems and barlines as glyphs, so it finds them itself, then
  uses the shared parts.
- `common.py`: what doesn't depend on the program: measure assembly, beams, tuplets, lyric
  alignment, ties, hairpins, voices, and the music21/MusicXML output.

## Adding a backend

A new backend is a module that provides `detect(doc) -> bool` (given a PyMuPDF document) and
`convert(src, dst, first_page, last_page) -> list[str]` (the warnings), registered in `BACKENDS`.
For a program that draws its staves as vector lines, this is usually a profile for `vector` and
`convert = vector.convert(..., fnt=PROFILE)`.

A reference score for a new backend is a PDF together with the MusicXML exported from the same
file by the same program, named alike (`X.pdf`, `X.mxl`).

## Credits for the test scores

The test scores in `tests/` (except those below) come from the
[Choral Public Domain Library](https://www.cpdl.org) and are distributed under the
[CPDL license](https://www.cpdl.org/wiki/index.php/ChoralWiki:CPDL):

- Heinrich Schütz, *Die mit Tränen säen werden* (SWV 378), typeset by Oscar Smith (2019), from its
  [CPDL page](https://www.cpdl.org/wiki/index.php/Die_mit_Tr%C3%A4nen_s%C3%A4en_werden_mit_Freuden_ernten,_SWV_378_(Heinrich_Sch%C3%BCtz)).
- Antonio Vivaldi, *Dixit Dominus* RV 595, first movement, typeset by jamc.
- Johannes Brahms, *Neue Liebeslieder* op. 65 no. 15, *Zum Schluss*, in two engravings: one made
  with Sibelius, and one with Capella from James Gibb editions.
- John Blacking, *Te Deum* (1963).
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
