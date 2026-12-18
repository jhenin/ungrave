# ungrave: bringing engraved music back to life

Convert vector PDF scores to **MusicXML** without optical recognition, by reversing the engraving process.
Free and open-source software that runs on your computer. No subscription, no connection, no AI.

PDFs exported from notation programs are vector files. Notes, clefs and accidentals are
characters of an embedded music font placed at exact coordinates, and staff lines, stems, beams,
ties and hairpins are vector paths.
Music OCR tools (OMR) rasterize the vector file and then decode it using image recognition technology.
ungrave reads those glyphs and paths directly from the PDF and rebuilds the notation from them.
This is a much simpler task that runs quickly on any computer.

Supported source programs: Capella, Encore, Finale, LilyPond, MuseScore, and Sibelius. Other programs
are read through their music font when ungrave knows it (NoteWorthy Composer's, for example), and a new font
can be taught to ungrave without programming (see "When a score can't be read" below).
The PDF must come straight from the notation program (exported, or printed to a PDF printer), not scanned.

## Install

**[Download ungrave](https://jhenin.github.io/ungrave/)** for Windows, macOS or Linux: an ordinary installer (Windows),
disk image (macOS) or AppImage (Linux), with nothing else to install. The page also explains the warning your
system shows the first time (the apps aren't signed yet).

**[Or try it in your browser](https://jhenin.github.io/ungrave/app/)**, without installing anything: the same
conversion and proof, run in the browser (your PDF is not uploaded; the first visit downloads about 30 MB). Teaching
ungrave a new music font needs the desktop app.

For users of Python tools: with [uv](https://docs.astral.sh/uv/), one command opens ungrave, with nothing else to
install (uv brings its own Python):

```sh
uvx ungrave
```

(the first time, uv downloads ungrave and what it needs, Qt for the window included, into its cache). To install it
for good, with [pipx](https://pipx.pypa.io) (Python 3.10 or later) or uv:

```sh
pipx install ungrave
# or
uv tool install ungrave
```

Or, into the current Python environment, `pip install ungrave`. Then `ungrave` opens the window and `ungrave-cli`
converts from the command line.

## Use

### The window

`ungrave` (or `ungrave score.pdf`) opens the window, on Windows, macOS and Linux:

- open a PDF (or drop it on the window): it is converted at once. The second row (pages, source program,
  "Keep breaks") is for converting again differently;
- the **Proof** tab shows each page of the original beside the result as read, with the warnings listed beside it.
  Selecting a warning shows its place; clicking a place marked in red selects its warning; **Save proof...** keeps
  the proof PDF;
- **Save MusicXML...** writes the `.mxl` (it asks before replacing a file ungrave didn't write), **Open in notation
  program** opens it in yours;
- when something needs fixing, a bar under the buttons says so. Symbols ungrave didn't read: **Teach them...** opens
  the **Unknown characters** tab, each shown in place in the score with a guess of what it is; choose what it is,
  save, and **Convert again**. Your answers are kept in your own glyph data (below). **Glyphs...** opens that tab
  at any time. A PDF that can't be read at all: the **Diagnosis** tab says why, and whether its music font can be
  taught;
- new versions: on its second launch the window asks whether to check for them. If you say yes, it asks GitHub at most
  once a day (nothing else is sent), and a newer version shows as a link in the header. **About** changes your choice.

### The command line

```sh
ungrave-cli score.pdf                    # writes score.mxl
ungrave-cli score.pdf -o out.musicxml    # plain (uncompressed) MusicXML, or another name
ungrave-cli score.pdf -p 1-2             # only pages 1 to 2
ungrave-cli score.pdf --source finale    # don't guess the source program
ungrave-cli score.pdf --proof            # also writes score.proof.pdf, to check the result
ungrave-cli score.pdf --keep-breaks      # keep the PDF's line and page breaks
```

Open the resulting `.mxl` file (compressed MusicXML) in MuseScore, Sibelius, Finale, Dorico or any
program that reads MusicXML.

The program that made the PDF is detected automatically; `--source` (`-s`) overrides it. With
`-p`, the whole PDF is still read (for time signatures, part names and ties across pages), but
only the requested pages are written.

ungrave never replaces a file it didn't write: if `score.mxl` already exists (for example the
MusicXML exported with the PDF), it stops and asks for another name (`-o`), or `--force`.

The result leaves out the PDF's line and page breaks: the notation program lays the score out anew
(its own page size, staff size, parts). `--keep-breaks` (in the window, "Keep breaks") keeps them, so
that the result opens looking like the original; a notation program may need more room than the
original's program for the same measures, though, and then splits systems and pushes pages.

`--proof` writes a PDF to check the result with: each page of the original, with the places
that raised a warning marked in red, next to the same page rendered from the result, and the
page's warnings listed below.

### Warnings

Warnings are printed while converting. Read them: they are the converter's self-checks, and point
to the places worth checking in the result.

- `mN: duration X != Y`: the notes in measure N don't add up to the time signature. This usually
  means a misread rhythm or an unknown symbol. It can also be in the source itself: Encore allows
  overfull measures, and some scores end with a shortened last measure. `all parts mN-M: ...` or `most parts`: the
  parts agree with each other, so the notes are probably right, and the time signature or a barline is what to check
  (a change to triple time that isn't printed, for example). Where several measures in a
  row have the same length, the change of time signature is written.
- `time signature ... not read` or `in the middle of a measure`: a lone "3" of early music, or a signature printed after
  notes of its measure. The notes are right, the sign is to be added by hand.
- `mN-M: nothing printed on this staff`: a staff left blank while the others play.
- `A/B mN: notes at xX start at T1 and T2`: notes printed one above the other in two staves don't start
  at the same time in the result. A rhythm was misread in one of them, even though both measures add up.
- `unmatched arc`: a curve that could not be matched to notes as a tie or slur.
- `unknown glyph U+XXXX ... not read`: a music symbol the converter does not know. A hint at the end
  points to `ungrave-glyphs` (below).
- `lyric 'x' placed Npt from its note`: a syllable printed far from any note; check its placement.
- `N staves instead of M ...`: a system with hidden staves whose parts could not be identified.
- `source: ...` (first): the program that made the PDF wasn't recognised, so the PDF was read through its music
  font (as the program it belongs to), or through its symbols' shapes when the PDF printer renumbered the font.

### When a score can't be read

If ungrave can't read a PDF, it says why: for example the music is a scanned image, or the PDF uses a
music font ungrave doesn't know yet. The command `ungrave-glyphs score.pdf` (installed with ungrave) looks
at the PDF's fonts in detail. It shows the symbols ungrave doesn't know, with a guess for each, and
`--sheet symbols.pdf` shows each of them in place in the score, drawn in red. The window's Unknown characters tab, or
`ungrave-glyphs score.pdf --wizard --user`, goes through those symbols one by one, proposes what each one
probably is (from its shape, its place and its name), and records your answers; for a music font ungrave
doesn't know at all, it first asks a couple of questions about the font, and ungrave then reads it with no
programming.

Your answers go to your own glyph data folder, read over ungrave's own tables and kept across upgrades:
`~/.local/share/ungrave/fonts` on Linux, `~/Library/Application Support/ungrave/fonts` on macOS,
`%APPDATA%\ungrave\fonts` on Windows (or the folder named by the `UNGRAVE_DATA` environment variable). The
`.shapes.json` files there hold the shapes of the symbols ungrave has read in your PDFs, one per font family
(learned at each conversion, to recognise those symbols in a PDF whose font was renumbered). When a newer
ungrave knows an entry of yours alike, it removes it from your files (once per update; an answer of yours that
differs from ungrave's stays, and wins). Each
file there is a small text file: please send it with an [issue](https://github.com/jhenin/ungrave/issues), so
that everyone's ungrave reads that font. (Without `--user`, `ungrave-glyphs` writes into ungrave's own tables,
for a development install.)

## What is converted

- Staves, systems and barlines (single, double, final); any number of staves per system
- Part names and abbreviations from the staff labels. Systems that hide empty staves are matched to
  the parts by their labels, or else by clef and pitch range
- Staff groups: brackets and square brackets become part groups; braced staves (piano) become one
  part with several staves
- Clefs (treble, treble-8, bass, bass-8, C clefs, percussion; changes inside a staff too), key signatures (including changes after a
  barline), time signatures (numbers, common and cut time, additive numerators such as 2+3+2/8)
- Notes and chords, accidentals as printed (cautionary and double ones too), dots, rests (whole-measure rests too); rhythm
  from beams, flags and tuplet numbers; beaming is written as printed; other notehead shapes (x, diamond,
  triangle, slash...: percussion, spoken, whistled notes, harmonics) by their value, written with their shape
- Percussion: one-line staves, unpitched notes
- Grace notes (with their slash, when it is drawn as a stroke) and cue notes, small ossia notes printed against the
  normal ones; multi-measure rests
- Measured tremolos: strokes across a stem (drawn as lines or as one symbol), and two-note tremolos (strokes
  between the stems of two notes)
- Notes drawn as one symbol, head and stem together (Capella 3's font)
- Several voices on a staff (Finale layers, Sibelius, Capella and MuseScore voices, crossed voices and unisons),
  including voices that enter or leave mid-measure
- Ties (per note within chords, across system breaks, between voices) and slurs
- Lyrics with hyphenation and several verses, also a translation in italics or the text in another alphabet under it
- Dynamics, hairpins, articulations (accent, staccato, staccatissimo, tenuto, marcato, and several drawn as one
  symbol), ornaments
  (trills, mordents, turns), string marks (up and down bow, harmonics), arpeggios, fermatas (over notes, rests or
  barlines), breath marks, with their placement above or below the staff
- Text expressions, dashed text lines ("rit. - - -"), rehearsal marks, metronome marks
- Title, subtitle, composer, lyricist and arranger from the page-1 header
- Repeat barlines and first/second endings (voltas); segno and coda signs, To Coda, Fine, D.C. and D.S. (al Fine, al
  Coda), written so that notation programs can play them. MuseScore 4 makes them jumps only with "Infer text type based
  on content where possible" on in its import preferences; else they are plain text there
- Figured bass: the figures under a continuo staff, with their accidentals and slashed figures (6 with a stroke),
  written as MusicXML figured bass
- Early-music editions: unmetered measures (senza misura), breves and longas, incipits and the voices' ranges
  (left out), musica ficta (accidentals printed above a note), barlines that don't cross the staves (short
  or tick barlines, Mensurstriche between the staves, dotted barlines), and C or cut-C time over measures of
  a breve (read as 4/2)
- Page size, margins, staff size, line and page breaks, and staves hidden in some systems, so that
  the result opens with a layout close to the PDF

## Current limits

- Not handled: ottava lines, chord symbols, lyric extender lines, measures split
  across a line break. Figured bass: figures above the staff,
  accidentals typed as text (# b) and continuation lines are not read.
- A PDF holding several instrumental parts one after the other (a book of parts) comes out as one long part.
- Slurs from one staff to another are dropped (with a warning).
- Tempo values that aren't printed (playback tempo) can't be recovered. Nor can lyric hyphens that the
  program left out for lack of room (MuseScore 4 does): such syllables come out as separate words.
- Some PDF printer drivers renumber the music font's characters (seen: an old Capella score printed
  through the Windows PostScript driver and Ghostscript). ungrave then recognises the symbols by their
  shapes, but only those of a font family it has seen: the ones it ships with, and every family it has
  read in your own PDFs (it keeps their shapes in your glyph data folder, see above). Symbols
  whose shape it hasn't seen are left out, with a warning.
- Each source program has been tested on a few scores. Symbols and layouts those scores don't
  use may be misread: watch the warnings.
- Encore: tested on three scores, none with a reference file.
- MuseScore: brace symbols don't make braced (piano) parts yet.
- Finale: two stemless notes in two voices at one place come out as a chord; a third layer is read
  as a voice of its own only in a measure that doesn't add up without it.
- LilyPond: tested on a few editions (versions 2.12 to 2.18). Musica ficta is written as an
  ordinary accidental, and ligature brackets are not read.

## Contributing

Bug reports with a sample PDF help most. To work on the code, run the tests or add support for
another notation program, see
[CONTRIBUTING.md](https://github.com/jhenin/ungrave/blob/master/CONTRIBUTING.md).

## License

ungrave is free software, released under the GNU General Public License, version 3 or
(at your option) any later version. See [LICENSE](https://github.com/jhenin/ungrave/blob/master/LICENSE).

The font data in `src/ungrave/fonts/data` (glyph tables and shape signatures) is under the MIT License instead, so
that other projects can reuse it: see its [LICENSE](https://github.com/jhenin/ungrave/blob/master/src/ungrave/fonts/data/LICENSE)
and [NOTICE.md](https://github.com/jhenin/ungrave/blob/master/src/ungrave/fonts/data/NOTICE.md), which
credits the data taken from other projects.
