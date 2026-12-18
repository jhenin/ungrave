"""What the stages of a conversion hand each other. Plain objects: no PDF, no MusicXML.

- `PageGraphic`: what a page draws (`extract.read_page`): music symbols, texts, lines and shapes, where they are. Only the
  reading of the PDF knows PyMuPDF's page objects.
- `SystemRead`, `StaffRead`: what the reading of a system found on each staff (`vector.parse_page`).
- `Note`, `Rest`: the events of a staff; a chord is a list of `Note`s.
- `Measure`: a measure of a part (`common.build`), from which the score is written.
- `Reading`: all of these, of a whole score.

Objects are compared by identity: two texts drawn alike are two texts."""
from __future__ import annotations

from dataclasses import dataclass, field, replace  # noqa: F401  (`replace`: a copy with some fields changed)
from typing import Any, NamedTuple

from .graph import LinkGraph


class HLine(NamedTuple):
    """A horizontal line."""
    x0: float
    x1: float
    y: float
    width: float


class VLine(NamedTuple):
    """A vertical line."""
    x: float
    y0: float
    y1: float
    width: float


class Glyph:
    """A character drawn in a font: `c` the character of the glyph tables, (x, y) its origin."""
    __slots__ = ('c', 'x', 'y', 'size', 'font', 'bbox')

    def __init__(self, c, x, y, size, font, bbox):
        self.c, self.x, self.y, self.size, self.font, self.bbox = c, x, y, size, font, bbox

    def __repr__(self):
        return f"{self.c}@({self.x:.1f},{self.y:.1f})"


class Beam:
    """Filled beam polygon (possibly slanted)."""

    def __init__(self, rect, pts):
        self.x0, self.x1, self.y0, self.y1 = rect.x0, rect.x1, rect.y0, rect.y1
        self.height = rect.height
        self.pts = pts

    def ymid_at(self, x):
        """Vertical centre of the polygon at abscissa x."""
        ys = self._ys_at(x)
        if not ys:
            return (self.y0 + self.y1) / 2
        return (min(ys) + max(ys)) / 2

    def thickness_at(self, x):
        """Vertical extent of the polygon at abscissa x (a steep beam's box is much taller)."""
        ys = self._ys_at(x)
        return max(ys) - min(ys) if ys else self.height

    def _ys_at(self, x):
        ys = []
        n = len(self.pts)
        for i in range(n):
            (ax, ay), (bx, by) = self.pts[i], self.pts[(i + 1) % n]
            if ax == bx:
                continue
            if min(ax, bx) - 0.01 <= x <= max(ax, bx) + 0.01:
                ys.append(ay + (by - ay) * (x - ax) / (bx - ax))
        return ys


@dataclass(eq=False, slots=True)
class Text:
    """A text span, then what the reading makes of it (`kind`)."""
    text: str
    x0: float
    x1: float
    y: float  # its baseline
    size: float
    font: str = ''
    flags: int = 0  # PyMuPDF's: 2 italic, 16 bold
    top: float | None = None  # of its box
    chars: list = field(default_factory=list)  # [(character, x, right end)]
    upwards: bool = False  # written upwards, beside a bracket
    music: bool = False  # a metronome note drawn in the music font
    symbols: bool = False  # music symbols set in a text font: read as glyphs
    # 'label', 'header', 'footer', 'measure-number', 'tuplet', 'maybe-tuplet', 'lyric', 'figure', 'tempo', 'tempo-part', 'volta',
    # 'jump', 'used'; None: not known yet, at the end an expression
    kind: str | None = None
    staff: Any = None  # the staff of a lyric
    label_staff: Any = None  # the staff a label names
    system_staff: Any = None  # the staff of a text line that is the upper system's, though nearer the next one
    boxed: bool = False  # in a box (rehearsal mark, measure number)
    tempo: tuple | None = None  # (x, label, (beat type, dots, number...)) of a metronome mark
    glyph: Glyph | None = None  # the music font's digit it stands for (LilyPond's figured bass)


@dataclass(eq=False, slots=True)
class PageGraphic:
    """What a page draws. Coordinates are PDF points, y downwards."""
    width: float
    height: float
    symbols: list = field(default_factory=list)  # [Glyph] of the music fonts
    glyphs: list = field(default_factory=list)  # [Glyph] of every font
    music_fonts: set = field(default_factory=set)  # their names
    texts: list = field(default_factory=list)  # [Text]
    hlines: list = field(default_factory=list)  # [HLine]
    vlines: list = field(default_factory=list)  # [VLine]: stems, barlines, brackets
    beams: list = field(default_factory=list)  # [Beam]
    arcs: list = field(default_factory=list)  # [Arc]: ties, slurs, braces
    boxes: list = field(default_factory=list)  # rectangles
    hooks: list = field(default_factory=list)  # rectangles of the tuplet bracket halves
    squares: list = field(default_factory=list)  # rectangles of the square brackets drawn as one path
    dashed: list = field(default_factory=list)  # [(x0, x1, y)] dashed horizontal lines
    vdashed: list = field(default_factory=list)  # [VLine] dashed vertical lines: barlines between the staves, never stems
    strokes: list = field(default_factory=list)  # [(x0, y0, x1, y1)] short steep lines: the slash of a figure or of a grace note
    slants: list = field(default_factory=list)  # [(x0, y0, x1, y1)] every slanted stroke, as drawn: hairpins are made of them
    moved: list = field(default_factory=list)  # `apart.move_codas`


class Staff:
    """A staff: bottom line `yb`, staff space `sp`. A one-line staff (`lines` 1: percussion) is a five-line
    staff whose middle line is its line, so that positions, the centre and the area of the staff read as
    usual; its barlines need only cross its line (`bar0`/`bar1`)."""

    def __init__(self, yb, x0, x1, sp, lines=5):
        self.yb, self.x0, self.x1 = yb, x0, x1
        self.sp = sp
        self.top = yb - 4 * sp
        self.lines = lines
        self.clef = None
        self.clefchanges = []  # (x, clef) of the clefs after the opening one
        self.key = 0

    def clef_at(self, x):
        """The clef in force at x: the last one drawn before it."""
        return next((c for cx, c in reversed(self.clefchanges) if cx < x), self.clef)

    @property
    def bar0(self):
        """Highest point a barline of the staff must reach (its top line)."""
        return self.top if self.lines == 5 else self.center - 0.5 * self.sp

    @property
    def bar1(self):
        """Lowest point a barline of the staff must reach (its bottom line)."""
        return self.yb if self.lines == 5 else self.center + 0.5 * self.sp

    @property
    def center(self):
        return self.yb - 2 * self.sp

    def dist(self, y):
        """Vertical distance from y to the staff (0 inside)."""
        return max(self.top - y, y - self.yb, 0)


class Note:
    """One notehead. `steps` = diatonic steps above the bottom staff line; `kind` = black/half/whole/breve/longa."""

    def __init__(self, g, kind, steps):
        self.g, self.x, self.y = g, g.x, g.y
        self.w = None  # the notehead's width
        self.kind = kind
        self.steps = steps
        self.acc = None
        self.acc_x = None  # x of its accidental
        self.ficta = False  # `acc` printed above the note (musica ficta): for this note only
        self.clef = None  # the clef in force at the note (None: the measure's)
        self.dots = 0
        self.stem = None  # (x, yend, dir)
        self.beams = 0
        self.dur = None
        self.voice = 1
        self.tie_start = False
        self.tie_stop = False
        self.slur_start = 0  # number of slurs starting / ending on this note
        self.slur_stop = 0
        self.slur_keys_start = []  # the arcs (keys) of slurs starting / ending here, when both ends are known
                                   # (a dashed slur's is ('dashed', key))
        self.slur_keys_stop = []
        self.open_arcs = 0  # arcs running off the system from this note, tie or slur (`links.resolve_open_arcs`)
        self.pending_cont = 0  # arcs from the previous system ending here
        self.runs_off = []  # the last notes reached by slurs starting here and running off the system
        self.lyrics = {}
        self.tuplet = None
        self.artic = []
        self.chord = [self]
        self.beam_rects = []
        self.all_beams = []  # every beam its stem ends at, those of the neighbouring staff's chords too
        self.flag_beams = 0  # the flags of its stem
        self.cross = False  # in a beam joining chords of two staves
        self.home = 0  # printed on another staff than its voice's: that staff's offset (`staff.cross_staff_beams`)
        self.beam_types = []
        self.grace = False  # a small notehead (grace note, or cue note)
        self.cue = False  # a cue note (small, in its measure's time: `staff.parse_staff`)
        self.slash = False  # a grace chord's slash across its stem (acciaccatura)
        self.shape = None  # notehead shape other than the usual one (MusicXML <notehead>: 'x', 'diamond'...)
        self.graces = []  # the grace chords just before this chord (on its first head), in order
        self.ossia = False  # a note of an ossia: small (`cue` too), printed against the note it may replace
        self.ossias = []  # the ossia chords printed against this chord (on its first head)
        self.tremolo = 0  # strokes of a measured tremolo across its stem
        self.tremolo2 = None  # a two-note tremolo: ('start' | 'stop', strokes between the two notes' stems)
        self.figures = []  # figured bass (on the chord's first head): [(fraction of the note, figures)]


@dataclass(eq=False, slots=True)
class Rest:
    dur: Any  # quarters (Fraction)
    x: float = 0
    y: float = 0
    glyph: str = ''
    w: float = 0  # its width
    voice: int = 1
    tuplet: tuple | None = None
    fermata: str | None = None  # 'fermata' | 'fermata-below'
    figures: list = field(default_factory=list)  # as `Note.figures`
    multi: int | None = None  # a multi-measure rest: its number of measures
    invisible: bool = False  # not printed


@dataclass(eq=False, slots=True)
class Jump:
    """A mark ordering the playing, as printed (`jumps.find_jumps`)."""
    kind: str  # 'segno' | 'coda' | 'tocoda' | 'fine' | 'dalsegno' | 'dacapo'
    text: str | None  # its words; None: the sign alone
    x0: float
    x1: float
    y: float
    staff: Any
    placement: str  # 'above' | 'below' that staff


@dataclass(eq=False, slots=True)
class Group:
    """Staves joined by a bracket..."""
    symbol: str  # 'bracket' | 'square'
    staves: list  # their indices in the system, or the parts'
    barthrough: bool = False  # the barlines cross the gaps between them
    name: str | None = None  # "Coro I"


@dataclass(eq=False, slots=True)
class StaffRead:
    """What was read on a staff of one system."""
    staff: Staff
    bars: list = field(default_factory=list)  # x of the barlines, the last one closing the staff
    chords: list = field(default_factory=list)  # [[Note...]]
    rests: list = field(default_factory=list)  # [Rest]
    barstyles: dict = field(default_factory=dict)  # {x: style}
    bar_fermatas: dict = field(default_factory=dict)  # {x: 'fermata' | 'fermata-below'}: over a barline
    repeats: dict = field(default_factory=dict)  # {x: 'forward' and/or 'backward'}
    dotted: list = field(default_factory=list)  # x of the dotted barlines
    mensur: list = field(default_factory=list)  # x of the barlines between the staves (Mensurstriche)
    times: list = field(default_factory=list)  # [(x, num, den[, symbol[, printed numerator]])]
    keychanges: list = field(default_factory=list)  # [(x, fifths)]
    time_on_change: bool = False  # times are written when they change, not where they are printed again
    dyn: list = field(default_factory=list)  # [(x, name[, placement])]
    # [(kind, x0, x1[, placement[, text[, continued]]])]: 'crescendo' / 'diminuendo', or 'dashes' for a dashed line after
    # `text` ("rit. - - -"); placement 'above' / 'below' the staff, None = the reader's default
    hairpins: list = field(default_factory=list)
    words: list = field(default_factory=list)  # [(x, text[, kind[, extra[, placement]]])]
    unmatched_numbers: list = field(default_factory=list)  # [(x, number)]: tuplet numbers that are none, written as words
    label: str = ''
    staffno: int = 1  # its number in a braced part
    brace_first: Staff | None = None  # the first staff of its brace, when it is another one
    part: int | None = None  # index of its part
    filler: bool = False  # a staff hidden in this system: rests only
    page: int = 0
    sysno: int = 0  # number of the system on its page, from 1
    moved: float = 0  # how much lower it was read than it is printed (`apart.move_codas`)
    apart: bool = False  # of a coda set apart: its system starts on the line of the one before
    glyphs: list = field(default_factory=list)  # [Glyph] of the staff


class SystemRead(list):
    """The staves of one system ([StaffRead], top to bottom) and what belongs to the whole system."""

    def __init__(self, staves=(), groups=(), voltas=()):
        super().__init__(staves)
        self.groups = list(groups)  # [Group]
        self.voltas = list(voltas)  # [(x0, x1, numbers or None, closed, staves)]: ending brackets
        self.jumps = []  # [Jump]
        self.assessment = None  # (`vector.assess_system`)
        self.messages = []  # the warnings of its reading
        self.links = LinkGraph()  # which symbol belongs to which, as the rules decided it


@dataclass(eq=False, slots=True)
class Measure:
    """A measure of a part."""
    events: list = field(default_factory=list)  # [('c', x, chord) | ('r', x, Rest)] by x
    meter: tuple | None = None  # (num, den[, symbol[, printed numerator]]) in force; None: not known
    time: tuple | None = None  # a time signature to write
    sp: float = 4.0  # its staff's staff space
    printed: tuple | None = None  # the meter printed, where `meter` is the length of its content (`score.lengths_by_content`)
    key: int = 0  # fifths
    clef: str | None = None  # in force at its start
    xa: float = 0  # x of its start and end
    xb: float = 0
    dyn: list = field(default_factory=list)  # as `StaffRead`'s
    words: list = field(default_factory=list)
    hp_points: list = field(default_factory=list)  # [(x, hairpin's id, 0 start | 1 stop)]
    hp_kind: dict = field(default_factory=dict)  # {hairpin's id: (kind, placement, text)}
    hp_cont: set = field(default_factory=set)  # ids of the dashed lines continued from the previous system
    newsys: bool = False  # starts a system
    apart: bool = False  # or only a coda set apart on its line
    barstyle: str | None = None  # of its closing barline
    open_bar: bool = False  # its closing barline doesn't cross the staff (Mensurstrich)
    bar_fermata: str | None = None
    repeat_start: bool = False
    repeat_end: bool = False
    volta: tuple | None = None  # (bracket key, numbers, closed, whether it is printed over this staff)
    jumps: list = field(default_factory=list)  # [(Jump, 'start' | 'end')]: where it may stand (`jumps.resolve`)
    multi: int | None = None  # the first of a multi-measure rest's measures: their number
    senza: bool = False  # unmetered: `meter` is its length (`common.fill_unmetered`)
    filler: bool = False  # of a staff hidden in its system
    page: int = 0
    where: str = ''  # "pN sM", for the warnings
    box: tuple | None = None  # where it is printed (x0, y0, x1, y1); None for a hidden staff's


@dataclass(eq=False, slots=True)
class Reading:
    """All that was read in a score, before it is put in time (`vector.read_score`). `scripts/readings.py` saves those of the
    test scores."""
    layouts: dict  # {page number: PageLayout or None}, with the page's `PageGraphic` (`P`)
    pages: dict  # {page number: ([SystemRead], info, warnings)}
    systems: list  # [SystemRead], of all pages
    parts: list  # [[Measure]], one list per staff
    names: list  # of the staves' parts
    abbrevs: list
    braces: list
    groups: list
    header: list
    first_music: int  # the first page with music
    warnings: list


@dataclass(eq=False, slots=True)
class Span:
    """Something drawn from one place to another: its two ends carry it."""
    kind: str  # 'slur' | 'crescendo' | 'diminuendo' | 'dashes' | 'tremolo'
    text: str | None = None  # of a dashed line
    placement: str | None = None
    dashed: bool = False  # a slur
    strokes: int = 0  # of a two-note tremolo
    since: int = 0  # number of the system it starts on


@dataclass(eq=False, slots=True)
class Event:
    """A chord or a rest of a voice, in time."""
    onset: Any  # quarters from the measure's start (Fraction)
    dur: Any  # quarters; a grace chord's: its written value
    chord: list | None = None  # [Note]; None: a rest
    rest: Rest | None = None
    pitches: list = field(default_factory=list)  # [(step, octave, alteration)] of the chord's notes
    graces: list = field(default_factory=list)  # [Event] just before it
    full: bool = False  # a rest of the whole measure
    tuplet: tuple | None = None  # (actual, normal)
    tuplet_ends: str | None = None  # 'start' | 'stop' | 'both': where its tuplet starts and ends
    spans: list = field(default_factory=list)  # [(Span, 'start' | 'stop')]: slurs, two-note tremolos
    figures: list = field(default_factory=list)  # figured bass: [(duration or None, figures)]


@dataclass(eq=False, slots=True)
class Mark:
    """What stands at a time of a measure, beside its notes."""
    onset: Any
    kind: str  # 'clef' | 'words' | 'rehearsal' | 'tempo' | 'dynamic' | 'span' | 'jump'
    value: Any = None  # the clef, text or dynamic's name; the Span; a tempo: (text, beat type, dots, number or None[, new
    #                    beat type, its dots]); a jump: (`Jump.kind`, its words or None, the name of its goal)
    placement: str | None = None
    end: str | None = None  # of a span: 'start' | 'stop'


@dataclass(eq=False, slots=True)
class ScoreMeasure:
    """A measure of a staff, as it is written."""
    number: str
    implicit: bool = False  # not counted: an upbeat, the second half of a measure split in two
    new: str | None = None  # 'system' | 'page': it starts one
    time: tuple | None = None  # as `Measure.time`
    senza: bool = False  # no time signature, from here on
    clef: str | None = None  # the clef to write at its start
    key: int | None = None  # the key to write at its start
    start_clef: str = 'treble'  # in force at its start
    lines: int | None = None  # the staff's number of lines, when it changes
    hidden: bool | None = None  # the staff is hidden (True) or shown (False) from here on
    multi: int | None = None  # the first of so many measures of rest, printed as one
    voices: dict = field(default_factory=dict)  # {voice: [Event]}
    main: int = 1  # the voice the marks were placed on
    marks: list = field(default_factory=list)  # [Mark]
    barstyle: str | None = None
    bar_fermata: str | None = None
    repeat_start: bool = False
    repeat_end: bool = False
    endings: list = field(default_factory=list)  # [(numbers, 'start' | 'stop' | 'discontinue', printed)]


@dataclass(eq=False, slots=True)
class ScorePart:
    name: str | None
    abbrev: str | None
    staves: list  # [[ScoreMeasure]]


@dataclass(eq=False, slots=True)
class Score:
    title: str
    parts: list  # [ScorePart]
    groups: list  # [Group], their `staves` the indices of parts
