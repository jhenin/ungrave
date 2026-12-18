# Reading and writing rules, by topic

Each rule with the reason it needs; the code's comments hold the details and thresholds (in staff spaces, `sp`). Where a number
of one program is given, it is what was measured on one or two scores.

## Size

Some distances are in points, right for staff spaces of 3.2-5.2 pt (all the test scores). `vector.lay_out_score` brings any other
score to 4 pt by rescaling the whole PDF in memory (`extract.resize`) before anything is read: so no stage knows of it, and what goes
out is divided by the scale (`geometry['scale']`, the page's layout). The staff space measured is believed only if the noteheads'
width agrees: at a wrong size, staves are missed or found several times. Write new distances in `sp` all the same.
`scripts/rescale.py --as-is` leaves the size as it is, and so finds the distances in points that decide a reading: those are converted
(stems, flags, barlines, voices in time, ends of hairpins, rest dots, brackets). Points are left where they mean "the same place", and
for what is the printer's: lines under `extract.HAIRLINE` are a bundle. Between texts, the unit is the text's size. Don't group by
rounded coordinates: equal ones may fall on either side of a limit (`extract.by_extent`, `texts.text_rows`, `layout.rows_of`).

## Conventions measured on the score

`vector.survey` measures each on every page before using it on any, one after the other (each needs the ones before). Always:
the page's own evidence first, the score's (`Conventions`) where it has none, the profile's setting last. Pages in another music
font (from another program, read by shapes: `shapes.decode_page`) are a group with conventions of their own.

- Barlines as thin as stems or thicker (`layout.thin_barlines`: probable barlines span a staff with no notehead at either end).
- Lyric style: the dominant text style below the staves, once one page has a word per four noteheads (vocal pages 0.5-1.5; an
  instrumental score's "cresc." 0.05-0.2). Never confirmed: no lyrics, the texts are expressions.
- Lyric row heights (`Conventions.lyrics_at`: usual = a tenth of the rows; a score of many crowded staves has one anywhere).
- Hyphens drawn as lines (MuseScore: a typed '-' is then text, spans split at gaps between characters) or typed (Finale,
  Sibelius, Capella: every '-' after a letter ends a syllable; not "ab-,", a word broken off).
- Side of the dynamics (`links.dynamic_votes`), apart for staves with and without lyrics, from those whose staff is certain.
- Style and depth of the figured bass; fonts of other verses.

## How programs draw

Glyph origins are the staff position; text boxes are line-height tall, so only their x extent is usable. Stems are lines at a
head's edge, beams filled polygons, ties and slurs filled lens shapes, braces and brackets curves left of the staves.

- **MuseScore**: SMuFL (Leland; 3.6 mixes in Bravura for dynamics and breath marks: a font of SMuFL staff symbols only is a
  music font too). A staff line is one segment per measure; barlines thicker than stems (3.6 draws them per staff, short).
  Tuplet numbers are italic text. `SLUR_TIPS`: a slur's tip stands over the head's centre, >= 0.85 sp off; a tie's 0.73.
  4.7 uses "oversized" heads (U+F4BA) with Bravura and Petaluma, whose time digits stand at centre -/+ 2 sp.
  MuseScore 2: MScore font; its repeat dots' origins are half a space under them.
- **Finale**: Maestro (symbol font: U+F000 + byte, Mac Roman), often with no program metadata (read through the font family).
  Stems as wide as barlines. Several beams in one path. Flags stack (8th + extensions). Italic digits are measure numbers, also
  inside a system. Voices = layers, rests about 3 sp off centre; a note of both voices printed once per stem. Dynamics about as far
  from the staff below as from theirs: the staff above counts 0.5 sp nearer (`dyn_above_bias`). Page 1's "Score" isn't the lyricist.
- **Sibelius**: Opus, Helsinki or Orso, one layout (`fonts/opus.py`); OpusSpecial holds rest dots, the clef's 8, braces. A head's box
  is its advance: an up stem may stand 40% inside. Dynamics as letters of OpusText or italic text; metronome notes as letters,
  only in those fonts (`MET_FONTS`). Ties may stand 2 sp off the heads and end well before the system's end. A syllable may
  stand a little lower than its line: rows are chains, 0.15 text sizes from one to the next.
- **Capella**: letters of its own encoding in anonymous subsets, so every font with noteheads is a music font
  (`music_fonts_by_heads`); capella3Regular is another layout ("U" breve, "u" fermata). The dot is at the right of its box
  (`DOT_IN_BOX`). Stems and barlines are thin filled rectangles of one width. Some symbols are drawn twice. Notes may be one glyph,
  head and stem (`[note]`). Measure numbers in boxes. Breves may be drawn with lines (`extract.drawn_breves`). Headers close to the staff.
- **LilyPond**: Emmentaler, characters renumbered but named in /Differences (`make_decode`); `<name>` = unknown. Time digits have
  their origin at the baseline. Ancient glyphs (mensural, petrucci) are the editor's display: dropped, but a modern edition's neomensural
  breves and longas are notes. Hyphens are left out between close syllables: nearer than `LYRIC_WORD_SPACE` (0.16 em) is one word.
  A tempo mark's notes are those of the staff in another size, next to a text "=" (`extract.drawn_tempo_notes`).
  A clef's 8 is a small italic text digit. Figures are smaller time digits of the music font.
- **Encore**: staves, stems, barlines and bracket are glyphs, read as lines from their ink (`LINE_GLYPHS`, `extract.glyph_lines`).
  Different heads for up and down stems; a flag's origin is its head's. Each arc is stroked four times (`stroked_arcs`).
  Dynamics stand on their staff's top line. `{` draws both dots of a repeat.
- **PostScript drivers** (Finale 2002, also others): every line is a bundle of hairlines a device pixel (0.06 pt) apart: joined for
  lines, beams and hairpins (`merge_hairlines`, `hairline_beams`, `merge_slants`). Curves are polygons of many points.
- NoteWorthy: a beam is a polygon per pair of stems (`merge_beam_pieces`); a flag's origin 2 sp below the tip.
- Black is a fill under 0.1 in every component (`NEAR_BLACK`): printers write 0.004 grey; marks by hand were 0.29, not read.
  Music painted over in white is read all the same.

## Staves, barlines, signatures

- Each staff is read in its own staff space where it differs from the page's; on a page of several sizes, line widths and the
  normal head size are scaled per staff, and a stem's least length is in its own staff's space.
- One-line staves (percussion) are five-line staves whose middle line is the line; their barlines' extent is `Staff.bar0`/`bar1`.
- `tick_barlines`: short barlines at one x on every staff; barlines between the staves only (Mensurstriche): a note across one is tied
  over it (`common.carry_over`). `missing_barlines`: one staff lacking what all the others have.
- Repeats: two dots beside a barline. Voltas: a hooked line over the top staff with its number; no hook at the end = open. Its number
  may be digits of the music font (LilyPond). Written in every part, `print-object="no"` where no bracket is printed.
- Jumps (`jumps.py`): signs and texts on one line are one mark ("D.S. (sign) al Coda"); a coda sign right after "D.C." only if a word
  leads to it ("al"), else it opens the next measure. Found before the lyrics, but "Fine" alone after them. Segno and coda at a
  measure's start, the others at the end of the one whose barline they reach. Two coda signs without "To Coda": leave at the
  first, land at the second, after the D.C. or D.S. "Coda" without a sign is a title unless something leads to it.
- A coda set apart (staves that stop and start again on one line, as MuseScore 4 engraves it; a coda sign or "Coda" at the gap, else
  it is an incipit): `apart.move_codas` moves it below its line before the layout, a system of its own. `StaffRead.moved` gives
  back the printed height; no line break is written there (`Measure.apart`).
- Multi-measure rests: a thick bar on the middle line, its count above (`multi_rests`); its end strokes are no barlines.
- A clef change applies after its x; a clef with no note after it is a courtesy. A key signature's signs come in their fixed order:
  other accidentals at a barline are a chord's (displaced heads and several columns counted).
- Time: numerator and denominator equally far from the centre; additive numerators. A symbol drawn over digits is one signature: the
  symbol shown, the digits' length. A symbol whose measures last twice its length in every part means that length (cut C for 4/2).
  No time signature at all: each measure lasts as long as its fullest voice (`senza`).
- Incipits (a short staff left of the first system) and ranges (one or two heads without stems before the
  opening time signature or clef) are set aside; other notes before a system's first signature are music (`drop_ambitus`).
- Early music's "3" alone, signatures in mid-measure: no meaning is made up for them (no tripla, no split measure). A warning; the
  measures last what they hold.

## Notes

- A head's stem is at its edge (the other edge for a displaced second); one ending at the head beats one passing through. A whole note
  never has one. An x head's starts at its corner. A head without a stem that needs one, touching a stemmed chord a step away, is
  that chord's third column (clusters).
- Beams count from the stem's tip inward; a long beam reaching one chord of a staff is another staff's. Cross-staff beams
  (`cross_staff_beams`): one group and one voice, on the staff with most of it; the others carry `Note.home`.
- Heads off the staff go to the staff whose ledger lines are drawn, up to 8 sp away.
- Dots: right of a head at its height (0.7 sp under it for the lower note of a second); centred over or under a head, a
  staccato. Two dots one above the other are of two notes. Whole notes over each other, some dotted and some not: two voices.
- Accidentals: the nearest head to the right at their height, several columns; centred above a note, musica ficta, for that
  note only. Two heads on one staff position (a cluster's G flat and G natural) each get their own, and their own tie (`numbered`).
- Small heads: cue notes in a measure without any normal one, else grace notes of the next chord (a stroke across the stem: slashed).
  One whose head overlaps a normal one's, by a fifth of its width, is an ossia (`Note.ossias`; grace notes stand 0.2 sp clear of
  their note at least, and at most touch the one before): cue notes at that note's time, in a voice of their own, with their printed stems.
- Articulations go to the chord they are centred on (either column of a second), of two voices the nearer; between two staves, to the
  one they stand beside (`marks_between_staves`). Fermatas also over rests and barlines. A wavy line after a chord is a fall-off.
- Tremolo: short strokes centred on a stem, or one glyph; between two stems, a two-note tremolo (each note half its value).

## Rhythm and voices

- Tuplets: a number is confirmed by a bracket, a beam group of n or a tremolo of n notes, on its staff or the neighbour on its side,
  before the looser rule (nearest run of n). A bracket may hold fewer notes filling n equal units. Digits of a text font, and
  italic digits where the program numbers measures inside a system (`maybe-tuplet`), need that confirmation.
- Two voices (`layer_voices`): stems both ways at one x or overlapping heads, rests off their place, different values at one x,
  a rest at a chord's x, two touching stemless notes of one pitch. Not: a rest moved out of its own beam's way, consecutive
  notes (stem down, then up, side by side). Voice 1 = stems up, rests above. Beamed chords are one voice.
- A voice of a braced part may pass to its other staff without a beam: a staff too short takes the chords there, of a voice that isn't
  full, that fill it in time with that staff's full voice, if only one choice does (`voices.take_from_next_staff`).
- A voice may enter or leave mid-measure: until two sound together there is one (`single_voice_runs`).
- `voices_by_rhythm` checks this on the measure's length, then `voices.repair` searches, only in measures that don't add up, the
  cheapest sharing among voices. Taken only when cheap (`LIMIT`: a dear one explains away another misreading), and when a voice
  fills the measure with what is printed (a silence put in would hide a note not read); notes sound together only with heads
  touching; several parts equally too long: the meter is wrong, not the voices.
- In time, the fullest voice leads; the others are placed on it by x (`score.other_voice_onset`), with hidden rests.
- A measure that doesn't have its meter's length in any part: the length most parts agree on is the measure's
  (`common.agreed_length`), in every part, those resting too (`score.lengths_by_content`). Several in a row of one length: a
  change of meter, written, and the printed one again after it; one alone: no signature, readers take its length from its notes.
  One warning for all of them (`score.report_lengths`: "all parts m54-66"); a part with another one is the suspect, and is warned
  about against that length. A staff printed blank: one warning for its run of measures.
- `check_onsets` warns when events at one x on two staves start at different times: misreadings that keep the total.
- An upbeat is measure 0, implicit; two short measures making one of their meter are `N` and an implicit `NX`.
- A staff blank in a system's last measure while others play keeps that measure (an invisible rest).

## Ties and slurs (`links.match_arcs`)

- A tie: a level arc whose ends are at the tied heads themselves, to the next chord of its voice (another voice's only at the very next
  onset). From the top of a chord to the top of the next it is a slur. An accidental giving another pitch makes it a slur.
- A tie from a dotted note starts after the dot, maybe nearer another voice's note.
- An arc goes to the staff whose heads its tips touch, not merely the nearest.
- Off the system's end: resolved with the next system's arcs (`resolve_open_arcs`): a tie if the next chord has the pitch and a
  continuation. One coming from before ends before the first chord's accidentals (up to 8 sp).
- Slurs are paired by their arc, else oldest first; one still open after two systems lost its end: dropped, with a warning.
- Dashed slurs are chains of small shapes (`dashed_arcs`).

## Texts

- Header: well above the first staff, or aligned like a header line; over the music, a tempo text. Title = largest. A text just above a
  metronome mark is its label. Metric modulations have two notes and no number. The footer is below the lowest lyrics.
- Lyrics: a style holding only "pizz." and "arco" is none. A syllable less than 0.75 text sizes lower, under no other, is of the same
  verse (verses are a text size apart). Rows (verses) at most 1.8 text sizes apart; after a wider gap only at a usual height. Another font of the same size (an
  editor's underlay) is lyrics on a lyric row if dense enough, four words at an unusual height. Right under a row with its words under
  that row's: another verse (`verse_rows`: a translation in italics, another alphabet); one or two words in italics are
  expressions ("unis.") unless the score has longer rows in that font.
- A syllable goes on in another font when touching; an elision sign joins two, also drawn in the music font (`extract.lyric_elisions`).
  Words go by their place on the line, not by text: a hyphen may stand in the gap inside one ("vais seaux,", Finale). One printed inside a wider one is dropped (warning).
- Composed letters (`extract.join_accents`): an accent drawn over its letter, a sideways parenthesis tying two. Fonts drawing Cyrillic
  under other codes: `fonts/data/text_fonts.toml`. A word printed twice at one place is one.
- A dynamic's staff: the upper one if its kind of staff takes them below and the lower one's doesn't take them above, and the
  reverse; else the nearest, with `dyn_above_bias`. cresc./dim. and dashed lines alike; other texts go to the staff below them.
  In time: a note's own up to 1 sp right of it (a text: 1.25), else between two notes; from 3 sp left of a barline the next measure's
  (`score.DYNAMIC_REACH`, `common.BAR_REACH`: where the references have them).
  ("Between a piano's staves: the upper" was tried and dropped: the references disagree.)
- A dashed line with no text, or its text in parentheses, at a system's start continues the part's last one.
- Numbers: at a system's start, above its top staff or under its last one, measure numbers; in boxes, measure numbers when most count
  the measures, else rehearsal marks.
- Figured bass: small upright digits on level rows in the upper half of the gap under a staff, with small accidentals attached to no
  note, looked for before lyrics; a stroke across a digit slashes it. Columns over one note share its time (`figure_times`).

## Parts

- `assign_parts`: labels first (a label naming several parts limits the choice to them), else the order-preserving choice of
  parts with the right clefs, near ranges and the previous system's parts (`PartProfile.match`: a search that leaves out what can't
  win, for an orchestra's millions of choices).
- Braced staves are one part. Bracket and brace are told apart by their reach; brackets may hold one staff. A name at a bracket's
  middle is the group's. Names may stand above a staff (Finale's percussion, a staff entering).
- A part left out of a system gets filler measures, hidden there. A single unlabelled part gets no name.

## Self-assessment (`vector.assess`)

Per system, without a reference: rhythm, onsets, warnings by category; `'links'` (`graph.check`) apart from the total. A side
channel (`Log.assessment`), never warnings. Blind spot: a voice entering late without printed rests.

## Writing (`score.py`, `musicxml.py`)

- The same score gives the same bytes: no date, part ids P1, P2..., fixed dates in the `.mxl`.
- Accidentals, beams, percussion stems are the printed ones. Pitched stems are left to the reader.
- Tempo marks are written once, in the top part (readers show them again otherwise), keeping the copy with a text; the text is a
  direction of its own with `system="only-top"` (in one with the metronome, MuseScore carries it to the next mark).
- MuseScore 4 prints a courtesy signature at a system's end even for a hidden one (none are written), and loses a metric
  modulation whose second note is dotted.
- Jumps: the sign or words with their `<sound>` (`dalsegno="segno"`...), in the top part, as MuseScore exports them. MuseScore 4 reads
  them as jumps only with its import preference "Infer text type" (`import/musicXml/importInferTextType`); 2 and 3 always.
- Dynamics and hairpins carry a `placement`. No `spread` on a wedge: MuseScore draws a flat line. `<credit-type>` for its header fields.
- Hairpins, dashed lines and marks between notes come after the staff's voices, in order of time, with <backup>/<forward>.
- Numbers of slurs and wedges are given once the part is written (an end may stand before its start in the file).
- Voices are numbered 1-4 on a part's first staff, 5-8 on the second: else MuseScore joins notes to the wrong voice.
- Percussion: `<unpitched>`, an instrument per position named after it ("Shaker F4"): without one MuseScore places the notes by its drum
  set; named like one of its own, it takes that one's heads and stems.
- Hidden staves: `<staff-details print-object="no">` (MuseScore honours it, verovio doesn't). Page margins from what is kept of the
  pages with music (`kept_extent`), in tenths of the PDF's staff space.
- The source's breaks are written; the CLI and the window strip them after the proof is made, unless `--keep-breaks`.
- Checking in MuseScore: `QT_QPA_PLATFORM=offscreen mscore4portable -o x.pdf x.musicxml`.
- music21 is for the tests and `compare.py` only. It doesn't read figured bass, and puts a dashed line's start on the next note.

## The proof (`proof.py`)

Each source page with its warnings marked, beside verovio's rendering. Warnings are located by their text: the prefixes `pN sM [NAME
mK]:` (NAME may be `all parts` or `most parts`, `mK` a run `mK-L`) and `xN` are an interface, keep them. Rendered pages are paired with source pages by their first measure. Verovio ignores hidden
staves, so a score that hides some is rendered twice and each page takes the nearer one. The fixes for verovio's SVG in MuPDF are in
its docstring. Its time is mostly verovio's own.
