"""The `Score` -> MusicXML: the only stage that knows the format. Writing decides nothing musical: accidentals, beams and
stems are the printed ones, the rest comes from `score.make_score`."""
import re
import zipfile
from fractions import Fraction as F
from math import lcm
from xml.etree import ElementTree as ET

from .common import PERCUSSION

# characters no XML file may hold: the codes of a font whose characters were renumbered, read as a text
NOT_XML = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
DOCTYPE = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 '
           'Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n')
# clef -> sign, line, octave change
CLEFS = {'treble': ('G', 2, 0), 'treble8': ('G', 2, -1), 'treble8va': ('G', 2, 1), 'treble15ma': ('G', 2, 2),
         'bass': ('F', 4, 0), 'bass8': ('F', 4, -1), 'alto': ('C', 3, 0), 'tenor': ('C', 4, 0), 'soprano': ('C', 1, 0),
         'mezzo': ('C', 2, 0), 'baritone': ('C', 5, 0), 'percussion': ('percussion', None, 0),
         'percussion1': ('percussion', None, 0)}
TYPES = {F(16): 'long', F(8): 'breve', F(4): 'whole', F(2): 'half', F(1): 'quarter', F(1, 2): 'eighth',
         **{F(4, n): f"{n}{'nd' if n % 10 == 2 else 'th'}" for n in (16, 32, 64, 128, 256, 512, 1024)}}
TYPE_LENGTH = {t: q for q, t in TYPES.items()}
ACCIDENTALS = {-2: 'flat-flat', -1: 'flat', 0: 'natural', 1: 'sharp', 2: 'double-sharp'}
BEAMS = {('start', None): 'begin', ('continue', None): 'continue', ('stop', None): 'end',
         ('partial', 'left'): 'backward hook', ('partial', 'right'): 'forward hook'}
# articulation values of the glyph tables -> (the element of <notations> they go in, name, attributes, text)
ARTICULATIONS = {
    'accent': ('articulations', 'accent', {}, None), 'tenuto': ('articulations', 'tenuto', {}, None),
    'staccato': ('articulations', 'staccato', {}, None), 'staccatissimo': ('articulations', 'staccatissimo', {}, None),
    'marcato': ('articulations', 'strong-accent', {'type': 'up'}, None),
    'breath': ('articulations', 'breath-mark', {}, None), 'caesura': ('articulations', 'caesura', {}, None),
    'caesura-single': ('articulations', 'caesura', {}, 'single'), 'falloff': ('articulations', 'falloff', {}, None),
    'up-bow': ('technical', 'up-bow', {}, None), 'down-bow': ('technical', 'down-bow', {}, None),
    'harmonic': ('technical', 'harmonic', {}, None),
    'trill': ('ornaments', 'trill-mark', {'placement': 'above'}, None),
    'mordent': ('ornaments', 'mordent', {'placement': 'above'}, None),
    'inverted-mordent': ('ornaments', 'inverted-mordent', {'placement': 'above'}, None),
    'turn': ('ornaments', 'turn', {'placement': 'above'}, None),
    'inverted-turn': ('ornaments', 'inverted-turn', {'placement': 'above'}, None)}
BAR_STYLES = {'double': 'light-light', 'final': 'light-heavy'}  # (the others: MusicXML's own names)
FERMATAS = {'fermata': 'upright', 'fermata-below': 'inverted'}
# how loud the dynamics are played (percent of a MIDI velocity of 90); the others as f
LOUDNESS = {'pppp': 12, 'ppp': 19, 'pp': 31, 'p': 44, 'mp': 57, 'mf': 69, 'f': 88, 'ff': 107, 'fff': 114, 'ffff': 120,
            'sf': 107, 'fp': 95}
SEMITONES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


def sub(parent, tag, text=None, **attrs):
    """Adds an element; an attribute that is None is left out, `_` stands for `-` in its name."""
    el = ET.SubElement(parent, tag, {k.replace('_', '-'): str(v) for k, v in attrs.items() if v is not None})
    if text is not None:
        el.text = str(text)
    return el


def note_type(dur, tuplet=None):
    """(type, dots) of a duration in quarters, within its tuplet (actual, normal); None if no single note lasts it."""
    written = dur * F(tuplet[0], tuplet[1]) if tuplet else dur
    for dots in range(5):
        name = TYPES.get(written / (2 - F(1, 2 ** dots)))
        if name:
            return name, dots
    return None


def quarters(name, dots):
    return TYPE_LENGTH[name] * (2 - F(1, 2 ** dots))


class SpanNumbers:
    """The numbers of slurs, wedges and dashed lines, which tell apart those open at a time, in the order of the file. Given
    once a part is written: a line may end in a voice written before the one it starts in."""

    def __init__(self):
        self.ends = {}  # id(span) -> [kind, first place, last place, [elements]]
        self.place = 0

    def add(self, span, element):
        self.place += 1
        e = self.ends.setdefault(id(span), [span.kind, self.place, self.place, []])
        e[2] = self.place
        e[3].append(element)

    def assign(self):
        last = {}  # (kind, number) -> the place where it is free again
        for kind, start, end, elements in sorted(self.ends.values(), key=lambda e: e[1]):
            kind = 'wedge' if kind in ('crescendo', 'diminuendo') else kind
            n = next(n for n in range(1, len(self.ends) + 2) if last.get((kind, n), 0) < start)
            last[kind, n] = end
            for el in elements:
                el.set('number', str(n))


def part_divisions(part):
    """Divisions of a quarter such that every duration and time of the part is a whole number of them."""
    times = [F(1)]
    for m in (m for ms in part.staves for m in ms):
        times += [k.onset for k in m.marks]
        for e in (e for v in m.voices.values() for e in v):
            times += [e.onset, e.dur] + [d for d, _ in e.figures if d is not None]
    return lcm(*(F(t).denominator for t in times))


class PartWriter:
    def __init__(self, part, pid, root):
        self.part, self.pid = part, pid
        self.divisions = part_divisions(part)
        self.several = len(part.staves) > 1
        self.element = sub(root, 'part', id=pid)
        self.numbers = SpanNumbers()
        self.instruments = []  # [(step, octave)]: the positions its unpitched notes use
        self.now = F(0)  # the time reached in the measure being written
        self.tempo = None  # quarters per minute, as last marked

    def write(self):
        for i in range(max((len(ms) for ms in self.part.staves), default=0)):
            self.measure([ms[i] if i < len(ms) else None for ms in self.part.staves], first=i == 0)
        self.numbers.assign()

    def ticks(self, t):
        return round(t * self.divisions)

    def move(self, el, t):
        """<backup> or <forward> to the time `t` of the measure."""
        if t != self.now:
            sub(sub(el, 'backup' if t < self.now else 'forward'), 'duration', self.ticks(abs(t - self.now)))
            self.now = t

    def measure(self, staves, first):
        top = staves[0]
        real = [(s, m) for s, m in enumerate(staves, 1) if m]
        el = sub(self.element, 'measure', implicit='yes' if top.implicit else None, number=top.number)
        if top.new:
            sub(el, 'print', **{f'new_{top.new}': 'yes'})
        self.attributes(el, top, real, first)
        self.barline(el, top, 'left')
        self.now = F(0)
        for s, m in real:
            self.move(el, F(0))
            self.staff(el, s, m)
        self.barline(el, top, 'right')

    def attributes(self, parent, top, staves, first):
        el = ET.Element('attributes')
        if first:
            sub(el, 'divisions', self.divisions)
        keys = [(s, m.key) for s, m in staves if m.key is not None]
        # (one for all the staves of the part, unless they differ)
        for s, key in keys[:1] if len({k for _, k in keys}) == 1 and len(keys) == len(staves) else keys:
            sub(sub(el, 'key', number=None if len(keys) == len(staves) and len({k for _, k in keys}) == 1 else s),
                'fifths', key)
        if top.time:
            t = sub(el, 'time', symbol=top.time[2] if len(top.time) > 2 and top.time[2] else None)
            # (an additive numerator is written as printed, 2+3+2+3/8)
            sub(t, 'beats', top.time[3] if len(top.time) > 3 and top.time[3] else top.time[0])
            sub(t, 'beat-type', top.time[1])
        if top.senza:
            sub(sub(el, 'time', print_object='no'), 'senza-misura')
        if first and self.several:
            sub(el, 'staves', len(staves))
        for s, m in staves:
            if m.clef:
                self.clef(el, m.clef, s)
        for s, m in staves:
            if m.lines or m.hidden is not None:
                d = sub(el, 'staff-details', number=self.staff_number(s),
                        print_object=None if m.hidden is None else 'no' if m.hidden else 'yes')
                if m.lines:
                    sub(d, 'staff-lines', m.lines)
        for s, m in staves:
            if m.multi:
                sub(sub(el, 'measure-style', number=self.staff_number(s)), 'multiple-rest', m.multi, use_symbols='no')
        if len(el):
            parent.append(el)

    def staff_number(self, s):
        return s if self.several else None

    def clef(self, parent, name, s):
        sign, line, octave = CLEFS[name]
        el = sub(parent, 'clef', number=self.staff_number(s))
        sub(el, 'sign', sign)
        if line:
            sub(el, 'line', line)
        if octave:
            sub(el, 'clef-octave-change', octave)

    def barline(self, parent, m, side):
        el = ET.Element('barline', location=side)
        if side == 'right':
            if m.barstyle:
                sub(el, 'bar-style', BAR_STYLES.get(m.barstyle, m.barstyle))
            if m.bar_fermata:
                sub(el, 'fermata', type=FERMATAS[m.bar_fermata])
        for nums, which, printed in m.endings:
            if (which == 'start') == (side == 'left'):
                sub(el, 'ending', number=nums, type=which, print_object=None if printed else 'no')
        if m.repeat_start and side == 'left':
            sub(el, 'repeat', direction='forward')
        if m.repeat_end and side == 'right':
            sub(el, 'repeat', direction='backward')
        if len(el):
            parent.append(el)

    def staff(self, parent, s, m):
        """The voices of a staff, one after the other from the measure's start, then its hairpins and dashed lines, in
        order of time. Voices are numbered 1-4 on the first staff, 5-8 on the second, as notation programs do."""
        voices = [(4 * (s - 1) + k, m.voices[v]) for k, v in enumerate(sorted(m.voices), 1)]
        # the other marks stand before the first voice's event that starts with them, else after the voices
        marks = [k for k in m.marks if k.kind != 'span']
        before, later = {}, [k for k in m.marks if k.kind == 'span']
        for k in marks:
            e = next((e for _, ev in voices for e in ev if e.onset == k.onset), None)
            if e:
                before.setdefault(id(e), []).append(k)
            else:
                later.append(k)
        clef = m.start_clef
        for number, events in voices:
            self.move(parent, F(0))
            for e in events:
                for k in before.get(id(e), ()):
                    self.mark(parent, k, s)
                self.event(parent, e, number, s, clef)
        end = max((e.onset + e.dur for _, ev in voices for e in ev), default=F(0))
        for k in sorted(later, key=lambda k: (k.onset, k.end == 'start')):
            self.move(parent, k.onset)
            self.mark(parent, k, s)
        if later:
            self.move(parent, end)

    def mark(self, parent, k, s):
        if k.kind == 'clef':
            self.clef(sub(parent, 'attributes'), k.value, s)
            return
        if k.kind == 'tempo' and k.value[0]:
            # A tempo text ("Joyfully" over "q = 100"): a direction of its own, a system mark (MuseScore shows it even when
            # the top part's staff is hidden). In the metronome's direction, as MuseScore exports it, MuseScore and verovio
            # carry the words over to the next metronome mark.
            el = sub(parent, 'direction', placement='above', system='only-top')
            sub(sub(el, 'direction-type'), 'words', k.value[0], font_weight='bold')
            if self.several:
                sub(el, 'staff', s)
        el = sub(parent, 'direction', placement=k.placement)
        what = sub(el, 'direction-type')
        sound = None
        if k.kind in ('words', 'rehearsal'):
            sub(what, k.kind, k.value)
        elif k.kind == 'jump':
            kind, words, name = k.value
            sub(what, 'words' if words else 'segno' if kind == 'segno' else 'coda', words)
            sound = {kind: 'yes' if kind in ('dacapo', 'fine') else name}
        elif k.kind == 'dynamic':
            sub(sub(what, 'dynamics'), k.value)
            sound = {'dynamics': LOUDNESS.get(k.value, 88)}
        elif k.kind == 'tempo':
            sound = self.metronome(what, *k.value[1:])
        elif k.value.kind == 'dashes':
            # (as MuseScore writes a text line, "rit. - - -", and reads it back: after the text)
            if k.end == 'start' and k.value.text:
                sub(what, 'words', k.value.text)
                what = sub(el, 'direction-type')
            self.numbers.add(k.value, sub(what, 'dashes', type=k.end))
        else:
            # (no `spread`: MuseScore takes a start's spread="0" as the hairpin's height and draws a flat line)
            self.numbers.add(k.value, sub(what, 'wedge', type=k.value.kind if k.end == 'start' else 'stop'))
        if self.several:
            sub(el, 'staff', s)
        if sound:
            sub(el, 'sound', **sound)

    def metronome(self, parent, typ, dots, number, new_typ=None, new_dots=0):
        """A metronome mark, or a metric modulation ("half = dotted half"). Returns its playback."""
        el = sub(parent, 'metronome', parentheses='no')
        for t, d in ((typ, dots), (new_typ, new_dots)):
            if t:
                sub(el, 'beat-unit', t)
                for _ in range(d):
                    sub(el, 'beat-unit-dot')
        if number is not None:
            sub(el, 'per-minute', f'{float(number):g}')
            self.tempo = number * quarters(typ, dots)
        elif self.tempo:  # (the new note value lasts as long as the old one did)
            self.tempo = self.tempo * quarters(new_typ, new_dots) / quarters(typ, dots)
        return {'tempo': f'{float(self.tempo):g}'} if self.tempo else None

    def event(self, parent, e, voice, s, clef):
        for duration, figures in e.figures:
            fb = sub(parent, 'figured-bass')
            for prefix, number, suffix in figures:
                f = sub(fb, 'figure')
                for tag, v in (('prefix', prefix), ('figure-number', number), ('suffix', suffix)):
                    if v:
                        sub(f, tag, v)
            if duration is not None:
                sub(fb, 'duration', self.ticks(duration))
        for g in e.graces:
            self.chord(parent, g, voice, s, clef, grace=True)
        self.move(parent, e.onset)
        if e.chord:
            self.chord(parent, e, voice, s, clef)
        elif e.rest.invisible and not note_type(e.dur):
            self.move(parent, e.onset + e.dur)
        else:
            self.rest(parent, e, voice, s)
        self.now = e.onset + e.dur

    def rest(self, parent, e, voice, s):
        hidden = e.rest.invisible
        el = sub(parent, 'note', print_object='no' if hidden else None, print_spacing='yes' if hidden else None)
        sub(el, 'rest', measure='yes' if e.full else None)
        sub(el, 'duration', self.ticks(e.dur))
        sub(el, 'voice', voice)
        if not e.full:
            self.value(el, e)
            self.time_modification(el, e)
        if self.several:
            sub(el, 'staff', s)
        self.notations(el, e, [e.rest.fermata] if e.rest.fermata else [])

    def chord(self, parent, e, voice, s, clef, grace=False):
        """The notes of a chord, or grace chord."""
        head = e.chord[0]
        for i, (h, (step, octave, alter)) in enumerate(zip(e.chord, e.pitches)):
            el = sub(parent, 'note')
            if grace:
                sub(el, 'grace', slash='yes' if head.slash else 'no')
            elif head.cue:
                sub(el, 'cue')
            if i:
                sub(el, 'chord')
            unpitched = (head.clef or clef) in PERCUSSION
            if unpitched:
                self.position(el, step, octave)
            else:
                p = sub(el, 'pitch')
                sub(p, 'step', step)
                if alter:
                    sub(p, 'alter', alter)
                sub(p, 'octave', octave)
            ties = [t for t, on in (('stop', h.tie_stop), ('start', h.tie_start)) if on and not grace]
            if not grace:
                sub(el, 'duration', self.ticks(e.dur))
                if not head.cue:  # (MusicXML gives cue notes only the <tied> notation)
                    for t in ties:
                        sub(el, 'tie', type=t)
            if unpitched:
                sub(el, 'instrument', id=self.instrument(step, octave))
            sub(el, 'voice', voice)
            self.value(el, e, size='cue' if head.cue else None)
            if h.acc is not None:
                sub(el, 'accidental', ACCIDENTALS[h.acc])
            self.time_modification(el, e)
            if (unpitched or head.ossia or head.ossias) and head.stem:
                # (stems as printed: a reader's default for a percussion staff is its drum set's, or down on a one-line
                # staff, MuseScore; an ossia's often goes the same way as that of the note it stands against, where a reader
                # would turn one of them; other pitched notes are left to the readers' rules)
                sub(el, 'stem', 'up' if head.stem[2] < 0 else 'down')
            if h.shape:
                sub(el, 'notehead', h.shape)
            if self.several:
                sub(el, 'staff', s + head.home)  # (a chord may be printed on the neighbouring staff)
            if i == 0:
                for n, beam in enumerate(head.beam_types, 1):
                    sub(el, 'beam', BEAMS[beam], number=n)
            self.notations(el, e, head.artic if i == 0 and not grace else [], ties, first=i == 0)
            if i == 0 and not grace:
                for verse, (text, syllabic) in sorted(head.lyrics.items()):
                    ly = sub(el, 'lyric', number=verse)
                    sub(ly, 'syllabic', syllabic)
                    sub(ly, 'text', text)

    def position(self, el, step, octave):
        u = sub(el, 'unpitched')
        sub(u, 'display-step', step)
        sub(u, 'display-octave', octave)

    def instrument(self, step, octave):
        """The instrument of an unpitched note: each position a part uses is one of its own (bongos: high and low).
        MuseScore places an unpitched note without one by its default drum set, not where it is written, and with one it
        reads a one-line staff's line as E4 (`percussion1`)."""
        if (step, octave) not in self.instruments:
            self.instruments.append((step, octave))
        return f'{self.pid}-I{self.instruments.index((step, octave)) + 1}'

    def value(self, el, e, size=None):
        written = note_type(e.dur, e.tuplet)
        if written:
            sub(el, 'type', written[0], size=size)
            for _ in range(written[1]):
                sub(el, 'dot')

    def time_modification(self, el, e):
        if e.tuplet:
            actual, normal = e.tuplet[:2]
            t = sub(el, 'time-modification')
            sub(t, 'actual-notes', actual)
            sub(t, 'normal-notes', normal)
            written = note_type(e.dur, e.tuplet)
            if written:
                sub(t, 'normal-type', written[0])
                for _ in range(written[1]):
                    sub(t, 'normal-dot')

    def notations(self, parent, e, marks, ties=(), first=True):
        """Ties of one note; on a chord's first note (or a rest), also what belongs to the whole chord."""
        el = ET.Element('notations')
        for t in ties:
            sub(el, 'tied', type=t)
        if e.chord and 'arpeggio' in e.chord[0].artic:  # (on every note of the chord)
            sub(el, 'arpeggiate')
        if first:
            for span, end in e.spans:
                if span.kind == 'slur':
                    self.numbers.add(span, sub(el, 'slur', type=end,
                                               line_type='dashed' if span.dashed and end == 'start' else None))
            self.tuplet(el, e)
            groups = {}
            for a in marks:
                if a in FERMATAS:
                    sub(el, 'fermata', type=FERMATAS[a])
                elif a in ARTICULATIONS:
                    group, tag, attrs, text = ARTICULATIONS[a]
                    if group not in groups:
                        groups[group] = sub(el, group)
                    sub(groups[group], tag, text, **attrs)
            head = e.chord[0] if e.chord else None
            trem = [(span, end) for span, end in e.spans if span.kind == 'tremolo']
            if trem or (head and head.tremolo):
                if 'ornaments' not in groups:
                    groups['ornaments'] = sub(el, 'ornaments')
                if head.tremolo:
                    sub(groups['ornaments'], 'tremolo', min(head.tremolo, 4), type='single')
                for span, end in trem:
                    sub(groups['ornaments'], 'tremolo', span.strokes, type=end)
        if len(el):
            parent.append(el)

    def tuplet(self, parent, e):
        if not e.tuplet_ends:
            return
        two_note = e.chord and e.chord[0].tremolo2  # (a time modification, not a printed tuplet)
        if e.tuplet_ends in ('start', 'both'):
            el = sub(parent, 'tuplet', type='start', number=1, placement='above',
                     bracket='no' if two_note or e.tuplet_ends == 'both' else 'yes', show_number='none' if two_note else None)
            written = note_type(e.dur, e.tuplet)
            for tag, n in (('actual', e.tuplet[0]), ('normal', e.tuplet[1])):
                t = sub(el, f'tuplet-{tag}')
                sub(t, 'tuplet-number', n)
                if written:
                    sub(t, 'tuplet-type', written[0])
                    for _ in range(written[1]):
                        sub(t, 'tuplet-dot')
        if e.tuplet_ends in ('stop', 'both'):
            sub(parent, 'tuplet', type='stop', number=1)


def score_part(parent, part, pid, instruments):
    """<score-part>. The instruments of unpitched notes are named after the part and the position ("Shaker F4"): MuseScore
    takes one named like one of its own ("Shaker", also "Shaker 1") with that instrument's drum set, whose noteheads and
    stems override the printed ones. The MIDI key is the position's pitch (MusicXML counts from 1)."""
    el = sub(parent, 'score-part', id=pid)
    sub(el, 'part-name', part.name)
    if part.abbrev:
        sub(el, 'part-abbreviation', part.abbrev)
    ids = [f'{pid}-I{k}' for k in range(1, len(instruments) + 1)]
    for iid, (step, octave) in zip(ids, instruments):
        sub(sub(el, 'score-instrument', id=iid), 'instrument-name', f'{part.name or pid} {step}{octave}')
    for iid, (step, octave) in zip(ids, instruments):
        midi = sub(el, 'midi-instrument', id=iid)
        sub(midi, 'midi-channel', 10)
        sub(midi, 'midi-unpitched', 12 * (octave + 1) + SEMITONES[step] + 1)


def part_list(parent, score, writers):
    el = sub(parent, 'part-list')
    groups = sorted(score.groups, key=lambda g: (min(g.staves), -len(g.staves)))  # (the outer ones first)
    for i, (part, w) in enumerate(zip(score.parts, writers)):
        for n, g in enumerate(groups, 1):
            if min(g.staves) == i:
                pg = sub(el, 'part-group', type='start', number=n)
                if g.name:
                    sub(pg, 'group-name', g.name)
                sub(pg, 'group-symbol', g.symbol)
                sub(pg, 'group-barline', 'yes' if g.barthrough else 'no')
        score_part(el, part, w.pid, w.instruments)
        for n, g in reversed(list(enumerate(groups, 1))):
            if max(g.staves) == i:
                sub(el, 'part-group', type='stop', number=n)


def header(root, title, info, page):
    """Title, names, page size (`page`: see `common.page_layout`; without it readers use their own) and the visible
    header: <credit>s, positions in tenths from the page's bottom left corner, with the <credit-type> by which MuseScore
    knows the title, the composer..."""
    from . import __version__
    sub(sub(root, 'work'), 'work-title', title)
    sub(root, 'movement-title', title)
    ident = sub(root, 'identification')
    for role in ('composer', 'lyricist', 'arranger'):
        if role in info:
            sub(ident, 'creator', info[role], type=role)
    enc = sub(ident, 'encoding')
    sub(enc, 'software', f'ungrave {__version__}')  # (a file ungrave wrote may be overwritten: `ungrave.ours`)
    for what in ('accidental', 'beam', 'stem'):
        sub(enc, 'supports', element=what, type='yes')
    if page:
        k = 10 / page['sp']  # tenths per pt
        W, H = round(page['width'] * k), round(page['height'] * k)
        ml, mt, mr, mb = (round(v * k) for v in page['margins'])
        d = sub(root, 'defaults')
        scaling = sub(d, 'scaling')
        sub(scaling, 'millimeters', round(4 * page['sp'] * 25.4 / 72, 4))
        sub(scaling, 'tenths', 40)
        layout = sub(d, 'page-layout')
        sub(layout, 'page-height', H)
        sub(layout, 'page-width', W)
        margins = sub(layout, 'page-margins', type='both')
        for side, v in (('left', ml), ('right', mr), ('top', mt), ('bottom', mb)):
            sub(margins, f'{side}-margin', v)
    else:
        W, H, ml, mr = 1189, 1682, 70, 69  # A4
    for field, x, y, just, size in (('title', W / 2, H - 82, 'center', 24), ('subtitle', W / 2, H - 142, 'center', 16),
                                    ('composer', W - mr, H - 152, 'right', 11), ('arranger', ml, H - 152, 'left', 11),
                                    ('lyricist', ml, H - 182, 'left', 11)):
        if field in info:
            c = sub(root, 'credit', page=1)
            sub(c, 'credit-type', field)
            sub(c, 'credit-words', ('Arr.: ' if field == 'arranger' else '') + info[field], default_x=f'{x:g}',
                default_y=f'{y:g}', font_size=size, justify=just, halign=just, valign='top')


def score_xml(score, info, page=None):
    """The MusicXML text of `score`. `info`: title, subtitle, composer, arranger, lyricist, as far as known."""
    root = ET.Element('score-partwise', version='4.0')
    header(root, score.title, info, page)
    parts = ET.Element('parts')  # (written first: the list of parts names the instruments their notes use)
    writers = [PartWriter(p, f'P{i}', parts) for i, p in enumerate(score.parts, 1)]
    for w in writers:
        w.write()
    part_list(root, score, writers)
    root.extend(parts)
    ET.indent(root)
    return DOCTYPE + NOT_XML.sub('', ET.tostring(root, encoding='unicode')) + '\n'


def save(dst, xml):
    """Write MusicXML text: compressed when `dst` ends in .mxl, else plain."""
    if str(dst).lower().endswith('.mxl'):
        write_mxl(dst, xml)
    else:
        with open(dst, 'w', encoding='utf-8') as f:
            f.write(xml)


def read(path):
    """MusicXML text of a plain (.musicxml, .xml) or compressed (.mxl) file."""
    if not str(path).lower().endswith('.mxl'):
        with open(path, encoding='utf-8') as f:
            return f.read()
    with zipfile.ZipFile(path) as z:
        root = re.search(r'full-path="([^"]+)"', z.read('META-INF/container.xml').decode()).group(1)
        return z.read(root).decode('utf-8')


def strip_breaks(xml):
    """MusicXML text without the system and page breaks (`<print new-system/new-page>`), for a new
    layout in the reading program."""
    return re.sub(r'\n\s*<print new-(?:system|page)="yes"\s*/>', '', xml)


MXL_CONTAINER = ('<?xml version="1.0" encoding="UTF-8"?>\n<container>\n  <rootfiles>\n'
                 '    <rootfile full-path="score.musicxml" media-type="application/vnd.recordare.musicxml+xml"/>\n'
                 '  </rootfiles>\n</container>\n')


def write_mxl(dst, xml):
    """Write MusicXML text `xml` as a compressed .mxl: a zip with the `mimetype` entry first (stored),
    META-INF/container.xml naming the root file, and the score. Entries get a fixed date, so the
    file only changes when the score does."""
    def entry(name):
        return zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    with zipfile.ZipFile(dst, 'w') as z:
        z.writestr(entry('mimetype'), 'application/vnd.recordare.musicxml', zipfile.ZIP_STORED)
        z.writestr(entry('META-INF/container.xml'), MXL_CONTAINER, zipfile.ZIP_DEFLATED)
        z.writestr(entry('score.musicxml'), xml.encode('utf-8'), zipfile.ZIP_DEFLATED)
