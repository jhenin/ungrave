"""Font profiles: what differs between fonts and programs (glyph tables, symbol encodings, how to tell stems from
barlines, voices, placement habits). The reading functions take one as `fnt`."""
import types

C_CLEF_BY_LINE = {1: 'soprano', 2: 'mezzo', 3: 'alto', 4: 'tenor', 5: 'baritone'}

# Defaults of a font profile: the glyph tables of a music font and the drawing conventions of a program.
BASE = types.SimpleNamespace(
    NOTEHEADS={}, RESTS={}, ACCID={}, ACC_PAREN='', CLEFS={}, C_CLEF_BY_LINE=C_CLEF_BY_LINE,
    TIME_DIGITS={}, TIME_SYMBOLS={}, FLAGS={}, DOT='\0', TUPLET_DIGITS={}, TREMOLOS={},
    ARTIC={}, DYN={}, IGNORED=set(), MET_NOTES={}, MET_DOT='\0',
    NOTES={},            # notes drawn as one glyph: char -> (head, 'up' | 'down'), read as a notehead and a stem
    BRACE_GLYPHS='',     # brace/bracket glyphs joining the staves of a system
    REPEAT_DOTS='',      # dots of a repeat barline, when not the augmentation dot (SMuFL repeatDot)
    FLAG_AT_HEAD=False,  # a flag glyph's origin is its note's head, not the stem's tip (Encore's font)
    STROKED_ARCS=False,  # ties and slurs are stroked curves, drawn in pieces (Encore: two halves, each stroked twice)
    REPEAT_PAIRS='',     # one glyph drawing both dots of a repeat barline (Encore's '{')
    SEGNO='', CODA='',   # the signs to play from and to
    ELISION='',          # the tie under two syllables on one note, drawn in the music font (Finale)
    LINE_GLYPHS='',      # glyphs drawing straight lines (Encore's staves, stems, barlines): their ink is read as lines
    HEAD_SHAPES={},      # notehead char -> its shape when not the usual one (MusicXML <notehead>: 'x', 'diamond'...)
    BRACKET_ENDS='',     # the hooks at the ends of a bracket: known glyphs, joining nothing (their box may be a
                         # line-height text box reaching the next system)
    CLEF8='',            # glyph of a separate '8' under a clef (octave clef)
    TIME_PLUS='',        # glyph of the '+' of an additive time signature (2+3+2/8)
    TIME_DIGIT_DY=0,     # sp: a time-signature digit's origin below its center (LilyPond: 1, the baseline)
    TIME_SYMBOL_DY=0,    # sp: a time symbol's (C, cut C) origin below the staff's middle line (NoteWorthy: 1)
    LYRIC_GAP_SPLIT=None,  # em: a gap this wide between two characters of a lyric span splits it (MuseScore)
    SLUR_TIPS=False,     # an arc between equal pitches with its tips placed like a slur's is one (MuseScore)
    LYRIC_HYPHEN_SPLIT=False,  # every '-' in a lyric span after a letter ends a syllable (Finale sets close
                         # syllables without spaces: "vis-ce-ra"); else a '-' inside a span is text
    LYRIC_DASH_HYPHEN=False,  # a syllable ending in '-' is hyphenated (Capella); else the '-' is text (MuseScore)
    LYRIC_WORD_SPACE=None,  # em: two syllables of a row closer than this, no hyphen drawn between them, are one
                         # word (LilyPond: words at least 0.173 em apart, a word's pieces too close for a hyphen
                         # 0.03-0.15); None: a gap alone never joins syllables (MuseScore sets words as close)
    TEXT_SYMBOLS=None,   # regex: text spans made only of symbols set in a text font (e.g. dynamics letters)
    TEXT_SYMBOL_MAP={},  # their characters -> characters of the tables
    TEXT_SYMBOL_FONTS=(),  # only spans of these fonts (names without subset prefix); () = any font
    TEXT_SYMBOL_FONT='(text symbols)',  # the font name given to them
    ITALIC_DYNAMICS=True,  # a span of an italic text font spelling exactly a dynamic (f, mf, sfz...) is one
    MET_FONTS=(),        # metronome notes (MET_NOTES) only in these fonts (letters in a text font); () = any
    DOT_IN_BOX=None,     # (left, right) of the drawn dot, in font sizes left of its box's right end (Capella)
    BRACE_HEIGHT=None,   # brace glyph height / font size, origin at its bottom (None: use the glyph bbox)
    DYN_EXTRA='',        # glyphs that may be part of a dynamic run without naming it (e.g. parentheses)
    PLACED={},           # {page index: {(font, x, y): character}}: pages read by their glyphs' shapes (`shapes.decode_page`)
    decode=None,         # (glyph character, font name) -> character of the tables (None: as is)
    extra_fonts=(),      # names of other fonts whose glyphs are music symbols too
    music_fonts_by_heads=0,  # n > 0: also every font with at least n noteheads (font names vary per PDF)
    text_tuplets=True,   # italic digits that aren't measure numbers are tuplet numbers
    verticals=None,      # (vl, staves, sp, mus, fnt) -> (stems, barlines); None: barlines are thicker lines
    voices=None,         # (st, sdata, sp, log, where) -> assign 'voice' to chords/rests; None: `layer_voices`
    dyn_above_bias=0,    # a dynamic goes to the nearest staff, the one above it counting this many sp nearer
    text_filter=None,    # text span -> False to drop it (e.g. symbols of another font)
)


def profile(base=BASE, **kw):
    """A font profile: `base` with some attributes replaced."""
    return types.SimpleNamespace(**dict(vars(base), **kw))
