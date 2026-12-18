"""The measures of each staff -> the `Score` to write: what the notes mean in time. Upbeats and measures split in two, the
spelling of the notes, the voices placed on one timeline, slurs, hairpins and texts with their two ends. No PDF, no
MusicXML."""
import collections
from dataclasses import dataclass
from fractions import Fraction as F

from .common import agreed_length, boxed_numbers, check_onsets, numbered, key_alterations, note_name, untie_pitch_changes, voice_of
from .jumps import resolve
from .model import Event, Mark, Rest, Score, ScoreMeasure, ScorePart, Span, replace


REST_VALUES = [v for n in (4, 2, 1, F(1, 2), F(1, 4), F(1, 8), F(1, 16), F(1, 32), F(1, 64)) for v in (F(n), F(n) * 3 / 4)
               if v >= F(1, 64)]


def _dur(kind, obj):
    return obj.dur if kind == 'r' else obj[0].dur


def measure_length(m):
    """Quarters in a measure of its meter."""
    return F(m.meter[0] * 4, m.meter[1])


def voice_lengths(m):
    """{voice: the sum of its durations}."""
    tot = collections.defaultdict(F)
    for k, _, o in m.events:
        tot[voice_of(k, o)] += _dur(k, o)
    return tot


def short_measures(parts):
    """Measures as short as printed, in every part: (whether the first is an upbeat, {measure number: length}, the numbers
    of the second halves of split measures). The upbeat, and a measure split in two by a barline (a double barline at a key
    change, Sibelius numbering both halves): two consecutive measures, each equally short in every part with music,
    together as long as one measure of their meter."""
    def lengths(m):
        return max(voice_lengths(m).values(), default=F(0)), measure_length(m)
    parts = [ms for ms in parts if ms]
    lens = [lengths(ms[0]) for ms in parts]
    lens = [(got, full) for got, full in lens if got > 0]  # (a hidden staff's filler rests last 0)
    pickup = bool(lens) and all(got < full for got, full in lens) and len({got for got, _ in lens}) == 1
    short = {1: lens[0][0]} if pickup else {}
    split = set()
    for i in range(1 if pickup else 0, min((len(ms) for ms in parts), default=0) - 1):
        pair = [(lengths(ms[i]), lengths(ms[i + 1])) for ms in parts]
        pair = [(a, b) for a, b in pair if a[0] > 0 or b[0] > 0]
        if pair and all(a[0] > 0 and b[0] > 0 for a, b in pair) and len({(a[0], b[0]) for a, b in pair}) == 1 \
                and len({a[1] for a, _ in pair} | {b[1] for _, b in pair}) == 1:
            (la, full), (lb, _) = pair[0]
            if la < full and lb < full and la + lb == full and i + 1 not in short:
                short[i + 1], short[i + 2] = la, lb
                split.add(i + 2)
    return pickup, short, split


def lengths_by_content(parts, pickup, short):
    """A measure whose parts agree on another length than its meter's (`common.agreed_length`) lasts what it holds, in every
    part, those resting in it too. (Not an upbeat or a measure split in two.) Several in a row of one length are a change of
    meter that isn't printed: it is written, and the printed one after them. One alone is left to the reader as it is."""
    columns = [[ms[i] for ms in parts if i < len(ms)] for i in range(max(map(len, parts), default=0))]
    runs = []  # [first index, last, meter]
    for i, here in enumerate(columns):
        if i + 1 in short or pickup and i == 0 or any(m.senza for m in here) or len({measure_length(m) for m in here}) > 1:
            continue
        mlen = measure_length(here[0])
        length = agreed_length([max(voice_lengths(m).values()) for m in here if any(e[0] == 'c' for e in m.events)], mlen)
        if length is None:
            continue
        beat = here[0].meter[1]
        while (length * beat / 4).denominator > 1:
            beat *= 2
        meter = (int(length * beat / 4), beat)
        for m in here:
            m.printed, m.meter = m.meter, meter
        if runs and runs[-1][1:] == [i - 1, meter] and not any(m.time for m in here):
            runs[-1][1] = i
        else:
            runs.append([i, i, meter])
    # (not where a signature is printed: the source's own is kept)
    runs = [r for r in runs if r[1] > r[0] and not any(m.time for m in columns[r[0]])]
    for a, _, meter in runs:
        for m in columns[a]:
            m.time = meter
    for _, b, _ in runs:
        for m in columns[b + 1] if b + 1 < len(columns) else ():
            m.time = m.time or m.printed or m.meter


def tempo_on_top(parts):
    """Tempo marks are system marks: written once, in the top part (readers show them where they place system marks; one
    in another part is shown again there). The source may print one over each staff group."""
    if not parts or not parts[0]:
        return
    for mn in range(max(len(ms) for ms in parts)):
        here = [ms[mn] for ms in parts if mn < len(ms)]
        marks = [w for m in here for w in m.words if len(w) > 2 and w[2] == 'tempo']
        for m in here:
            m.words = [w for w in m.words if not (len(w) > 2 and w[2] == 'tempo')]
        seen = set()
        for w in sorted(marks, key=lambda w: (not w[1], w)):  # (one with its text first: "Joyfully" may be over one only)
            if w[3] not in seen and mn < len(parts[0]):
                seen.add(w[3])
                parts[0][mn].words.append(w)


def add_jumps(marks, parts, staff):
    """Puts the marks found by `jumps.resolve` in the measures of the top staff ([ScoreMeasure]): system marks, as a tempo."""
    for mn, side, j, kind, name in marks:
        m = staff[mn - 1]
        end = max((e.onset + e.dur for ev in m.voices.values() for e in ev), default=F(0))
        m.marks.append(Mark(F(0) if side == 'start' else end, 'jump', (kind, j.text, name),
                            'below' if j.placement == 'below' and len(parts) == 1 else 'above'))


def source_breaks(parts):
    """The source's line and page breaks: {measure number: 'system' or 'page'} (any part starting a system)."""
    breaks = {}
    for ms in parts:
        for mn, m in enumerate(ms, 1):
            if m.newsys and not m.apart and mn > 1:
                kind = 'page' if m.page != ms[mn - 2].page else 'system'
                if breaks.get(mn) != 'page':
                    breaks[mn] = kind
    return breaks


def spell(parts, pi, mn, tied):
    """{id(chord): [(step, octave, alteration)]} of the chords of measure `mn` of part `pi`, grace chords too. In x order
    over all voices (accidentals hold for the whole staff). `tied`: the alterations of the part's notes tied so far;
    updated. A chord printed on the neighbouring staff, in this one's voice, follows the accidentals of that staff, and
    this staff's notes those of the chords printed on it."""
    m = parts[pi][mn - 1]
    ev = m.events
    keyalt = key_alterations(m.key)
    measure_acc = {}
    spelled = {}

    def printed(pj, home, x1):
        out = []
        mj = parts[pj][mn - 1] if 0 <= pj < len(parts) and mn <= len(parts[pj]) else None
        for k, x, o in mj.events if mj else ():
            if k == 'c' and o[0].home == home and x < x1:
                out += [(x, note_name(h.clef or mj.clef, h.steps), h.acc) for h in o if h.acc is not None and not h.ficta]
        return out
    visits = [(pj, -d) for pj, d in ((pi - 1, -1), (pi + 1, 1)) if printed(pj, -d, 1e9)]
    for kind, x, obj in ev:
        if kind != 'c':
            continue
        for pj, d in visits:
            for xa, k, a in printed(pj, d, x):
                if xa > max((x2 for k2, x2, o2 in ev if k2 == 'c' and x2 < x and any(
                        h2.acc is not None and note_name(h2.clef or m.clef, h2.steps) == k for h2 in o2)), default=-1):
                    measure_acc[k] = a
        acc = measure_acc
        if obj[0].home:
            acc = {k: a for _, k, a in sorted(printed(pi + obj[0].home, 0, x) + printed(pi, obj[0].home, x),
                                              key=lambda a: a[0])}
        for chd in obj[0].graces + [obj] + obj[0].ossias:  # (grace notes come first: their accidentals hold too)
            pitches = []
            for n, h in numbered(chd):
                step, octv = k = note_name(h.clef or m.clef, h.steps)
                kt = k + (n,)
                if h.acc is not None and not h.ficta:
                    acc[k] = h.acc
                alter = h.acc if h.ficta else acc.get(k, keyalt.get(step, 0))
                if h.tie_stop and kt in tied:
                    alter = acc[k] = tied[kt]
                if h.tie_start:
                    tied[kt] = alter
                pitches.append((step, octv, alter))
            spelled[id(chd)] = pitches
    return spelled


# how far right of a note, in staff spaces, a dynamic or a text is still its own, not one between two notes: where most of the
# reference scores have them (dynamics are centred under their note, texts start at it). Further for marks that aren't of a note
# (rehearsal and tempo marks), and after the measure's last note, where there is no other
DYNAMIC_REACH, TEXT_REACH, MARK_REACH = 1, 1.25, 2
# how far apart, in staff spaces, notes of two voices sounding together may stand: displaced heads up to 1.8, the next notes from 2.3
VOICE_REACH = 2


class Slurs:
    """The slurs of a part being read, in order."""

    def __init__(self, name, log):
        self.name, self.log = name, log
        self.open = []  # [(arc key or None, Span, the Event it starts on)]
        self.system = 0

    def drop(self, entry):
        self.log(f"{self.name}: slur without an end")
        entry[2].spans.remove((entry[1], 'start'))

    def new_system(self):
        """A slur ends on its system or the next one, or the one after (an arc across a whole system is not read): one
        still open then lost its end, and would take that of a later slur."""
        self.system += 1
        for e in [e for e in self.open if e[1].since < self.system - 2]:
            self.drop(e)
            self.open.remove(e)

    def apply(self, event, where):
        """The slurs ending and starting on a chord. An end whose arc is known closes that arc's slur; the others close
        the oldest open slur without a key, else the oldest (slurs continued across a system break, ties turned into
        slurs)."""
        chd = event.chord
        keys = [k for h in chd for k in h.slur_keys_stop]
        for _ in range(sum(h.slur_stop for h in chd)):
            i = next((j for j, e in enumerate(self.open) if e[0] is not None and e[0] in keys), None)
            if i is not None:
                keys.remove(self.open[i][0])
            else:
                # (rather one begun on this system or the last)
                free = [j for j, e in enumerate(self.open) if e[0] is None]
                i = next((j for j in free if self.open[j][1].since >= self.system - 1),
                         free[0] if free else 0 if self.open else None)
            if i is None:
                self.log(f"{where}: slur end without a start")
                continue
            event.spans.append((self.open.pop(i)[1], 'stop'))
        starts = [k for h in chd for k in h.slur_keys_start]
        for j in range(sum(h.slur_start for h in chd)):
            key = starts[j] if j < len(starts) else None
            sl = Span('slur', dashed=isinstance(key, tuple), since=self.system)  # (a dashed one's key: ('dashed', arc))
            event.spans.append((sl, 'start'))
            self.open.append((key, sl, event))

    def close(self):
        for e in self.open:
            self.drop(e)


class Lines:
    """The hairpins and dashed lines of a part: both ends found, possibly systems apart."""

    def __init__(self, name, log):
        self.name, self.log = name, log
        self.ends = {}  # id of the line -> [(kind, placement, text), start, end], each end (ScoreMeasure, onset)
        self.last_dashes, self.cont_of = None, {}  # the last dashed line; continuation -> the line it extends

    def add(self, m, out, at):
        """The ends standing in the measure `m`, written as `out`. `at`: x -> onset."""
        for x, hid, k in m.hp_points:
            end = (out, at(x))
            if hid in m.hp_cont and (k == 1 or self.last_dashes is not None):
                # a dashed line continued from the previous system: it extends the part's last one
                if k == 0:
                    self.cont_of[hid] = self.last_dashes
                elif hid in self.cont_of:
                    self.ends[self.cont_of[hid]][2] = end
                    continue
                else:
                    self.cont_of[hid] = None
                if self.cont_of[hid] is not None:
                    continue
            self.ends.setdefault(hid, [m.hp_kind[hid], None, None])[1 + k] = end
            if k == 0 and m.hp_kind[hid][0] == 'dashes':
                self.last_dashes = hid

    def close(self):
        for (kind, place, text), start, end in self.ends.values():
            if start is None or end is None:
                self.log(f"{self.name}: incomplete {kind} {'line' if kind == 'dashes' else 'hairpin'}")
                continue
            span = Span(kind, text=text, placement=place)
            for (out, onset), which in ((start, 'start'), (end, 'stop')):
                out.marks.append(Mark(onset, 'span', span, place, which))


def text_mark(w, onset):
    """The Mark of a text (x, text[, kind[, extra[, placement]]]): kind None = words, 'rehearsal' = a rehearsal mark, 'tempo'
    = a metronome mark with extra = (beat type, dots, number), or a metric modulation with extra = (old beat type, dots,
    None, new beat type, dots)."""
    kind = w[2] if len(w) > 2 else None
    if kind == 'tempo':
        return Mark(onset, 'tempo', (w[1],) + tuple(w[3]), 'above')
    if kind == 'rehearsal':
        return Mark(onset, 'rehearsal', w[1])
    return Mark(onset, 'words', w[1], w[4] if len(w) > 4 else None)


def dynamic_mark(d, onset):
    return Mark(onset, 'dynamic', d[1], d[2] if len(d) > 2 else None)


def figure_times(figs, dur):
    """[(fraction, figures)] of one note lasting `dur` -> [(duration or None, figures)]: each column lasts until
    the next one, the fractions snapped to the note divided by a power of two (enough places for the columns,
    in order). One column: no duration."""
    if len(figs) == 1:
        return [(None, figs[0][1])]
    grid = 1
    while grid < len(figs):
        grid *= 2
    steps = []
    for i, (frac, _) in enumerate(figs):
        k = round(frac * grid)
        if steps:
            k = max(k, steps[-1] + 1)
        steps.append(min(k, grid - len(figs) + i))
    ends = steps[1:] + [grid]
    return [(F(e - b, grid) * dur, f) for b, e, (_, f) in zip(steps, ends, figs)]


def other_voice_onset(x, total, vev, main_t, placed, sp):
    """The onset, not before `total`, of an event at x of a voice placed on the main voice's timeline: it may start after
    the measure's start or pause (Finale layers: hidden rests). That of the main voice's event at the same x, if any.
    `vev`: the voice's events; `main_t`, `placed`: [(x, onset)] of the main voice's events, of every voice's so far."""
    near = [p for p in main_t if abs(p[0] - x) < VOICE_REACH * sp] or [p for p in placed if abs(p[0] - x) < 0.5 * sp]
    if not near:
        return total
    # (a note shifted by a head width for a unison/second may stand at the main voice's next event: keep the voice's own
    # time when one matches it; nor does it wait for an event at which another note of its own voice stands)
    xn, onset = min(near, key=lambda p: abs(p[0] - x))
    if any(t == total for _, t in near) or any(abs(e[1] - xn) < abs(x - xn) for e in vev):
        return total
    return max(onset, total)


def fill_gaps(events, length):
    """Puts hidden rests where a voice is silent without a printed rest, up to the measure's `length`."""
    at, out = F(0), []
    for e in events + [None]:
        until = e.onset if e else length
        while at < until:
            # in note values MusicXML can write (whole, dotted half, half...), largest first; else in one piece
            left = until - at
            q = next((v for v in REST_VALUES if v <= left), left) if left.denominator in (1, 2, 4, 8, 16, 32, 64) else left
            out.append(Event(at, q, rest=Rest(q, invisible=True)))
            at += q
        if e:
            out.append(e)
            at = e.onset + e.dur
    events[:] = out


def tuplet_ends(events):
    """Sets where the tuplets of a voice start and end: a tuplet ends once it lasts the time of its normal notes."""
    done, target = F(0), None
    for i, e in enumerate(events):
        if not e.tuplet:
            continue
        nxt = i + 1 < len(events) and events[i + 1].tuplet
        prev = i > 0 and events[i - 1].tuplet
        done += e.dur
        if not prev or target is None:
            if not nxt:
                e.tuplet_ends, done = 'both', F(0)
            else:
                e.tuplet_ends = 'start'
                target = e.dur * e.tuplet[0]  # (its written value times the normal notes)
        elif not nxt or done >= target:
            e.tuplet_ends, done, target = 'stop', F(0), None


class StaffWriter:
    """Makes the `ScoreMeasure`s of one part's staff, measure after measure."""

    def __init__(self, parts, pi, name, pickup, short, split, breaks, log):
        self.parts, self.pi, self.name, self.log = parts, pi, name, log
        self.pickup, self.short, self.split, self.breaks = pickup, short, split, breaks
        self.slurs, self.lines = Slurs(name, log), Lines(name, log)
        self.key = self.clef = None  # in force
        self.hidden = False
        self.tied = {}
        self.lengths = []  # [Lengths], a measure each
        self.tremolo = None  # the two-note tremolo started
        self.voltas = []  # [(ScoreMeasure, index, (bracket key, numbers, closed, printed))]

    def measures(self):
        out = [self.measure(mn, m) for mn, m in enumerate(self.parts[self.pi], 1)]
        self.endings()
        self.slurs.close()
        self.lines.close()
        return out

    def measure(self, mn, m):
        if m.newsys:
            self.slurs.new_system()
        number = (mn - 1 if self.pickup else mn) - sum(1 for k in self.split if k <= mn)
        out = ScoreMeasure(f"{number}{'X' if mn in self.split else ''}", implicit=number == 0 or mn in self.split,
                           new=self.breaks.get(mn), time=m.time, senza=m.senza and mn == 1, start_clef=m.clef)
        if m.clef != self.clef:
            out.clef = m.clef
            if 'percussion1' in (m.clef, self.clef):
                out.lines = 1 if m.clef == 'percussion1' else 5
            self.clef = m.clef
        if m.key != self.key:
            out.key = self.key = m.key
        if m.filler != self.hidden:
            # a staff left out of its system in the source (only rests there): not printed from here on
            out.hidden = self.hidden = m.filler
        self.place_events(mn, m, out)
        out.barstyle = None if m.repeat_end else m.barstyle
        out.bar_fermata, out.repeat_start, out.repeat_end = m.bar_fermata, m.repeat_start, m.repeat_end
        if m.volta:
            self.voltas.append((out, mn, m.volta))
        return out

    def place_events(self, mn, m, out):
        """The voices in time, and the marks with them."""
        spelled = spell(self.parts, self.pi, mn, self.tied)
        mlen = measure_length(m)
        by_voice = collections.defaultdict(list)
        for e in m.events:
            by_voice[voice_of(e[0], e[2])].append(e)
        vids = sorted(by_voice) or [1]
        # the timeline comes from the fullest voice (voice 1 may be a few sparse notes, Capella); the other voices are
        # placed on it by x
        lengths = voice_lengths(m)
        out.main = main = max(vids, key=lambda v: (lengths[v], -v))
        dyn, words = sorted(m.dyn), sorted(m.words)
        main_t, placed, totals = [], [], {}  # [(x, onset)] of the main voice, of all; {voice: its end}
        ossias = []  # [(onset, chord)]
        for v in [main] + [v for v in vids if v != main]:
            vev = by_voice[v]
            total = F(0)
            only_rest = len(vev) == 1 and vev[0][0] == 'r' and (len(vids) == 1 or vev[0][2].dur >= mlen)
            events = out.voices[v] = []
            for kind, x, obj in vev:
                if v != main and not only_rest and not (kind == 'r' and obj.invisible):
                    total = other_voice_onset(x, total, vev, main_t, placed, m.sp)
                if v == main:
                    if kind == 'c' and obj[0].clef and obj[0].clef != self.clef and not obj[0].home:
                        # a clef change inside the measure, before the first note it applies to
                        out.marks.append(Mark(total, 'clef', obj[0].clef))
                        self.clef = obj[0].clef
                    # texts and dynamics go with the main voice's timeline
                    last = obj is vev[-1][2]
                    while words and words[0][0] <= x + m.sp * (
                            MARK_REACH if last or len(words[0]) > 2 and words[0][2] in ('rehearsal', 'tempo') else TEXT_REACH):
                        out.marks.append(text_mark(words.pop(0), total))
                    while dyn and dyn[0][0] <= x + (MARK_REACH if last else DYNAMIC_REACH) * m.sp:
                        out.marks.append(dynamic_mark(dyn.pop(0), total))
                if kind == 'r':
                    e = self.rest_event(mn, m, obj, total, mlen, only_rest, out)
                else:
                    e = self.chord_event(obj, total, spelled, f"{m.where} {self.name} m{mn}")
                    ossias += [(total, chd) for chd in obj[0].ossias]
                events.append(e)
                placed.append((x, total))
                if v == main:
                    main_t.append((x, total))
                total += e.dur
            totals[v] = total
            if len(vids) > 1:
                fill_gaps(events, self.short.get(mn, mlen))
            tuplet_ends(events)
        self.place_ossias(ossias, out, spelled, self.short.get(mn, mlen), f"{m.where} {self.name} m{mn}")
        self.place_marks(m, out, dyn, words, placed, max(totals.values()))
        self.check_lengths(mn, m, by_voice, totals, mlen, main)

    def place_ossias(self, ossias, out, spelled, length, where):
        """An ossia's chords, each at the time of the one it may replace, in voices of their own after the others."""
        own = []
        for onset, chd in sorted(ossias, key=lambda o: o[0]):
            events = next((ev for ev in own if ev[-1].onset + ev[-1].dur <= onset), None)
            if events is None:
                own.append(events := [])
            events.append(self.chord_event(chd, onset, spelled, where))
        for v, events in enumerate(own, max(out.voices) + 1):
            fill_gaps(events, length)
            tuplet_ends(events)
            out.voices[v] = events

    def rest_event(self, mn, m, r, onset, mlen, only, out):
        """`only`: the only rest of its voice, so of the whole measure (the upbeat's lasts the upbeat)."""
        dur = self.short.get(mn, mlen) if only else r.dur
        if only and (m.multi or 0) > 1:
            out.multi = m.multi  # (written as printed: one bar for its measures)
        return Event(onset, dur, rest=r, full=only and mn not in self.short, tuplet=None if only else r.tuplet,
                     figures=figure_times(r.figures, dur) if r.figures else [])

    def chord_event(self, chd, onset, spelled, where):
        h = chd[0]
        e = Event(onset, h.dur, chord=chd, pitches=spelled[id(chd)], tuplet=h.tuplet,
                  figures=figure_times(h.figures, h.dur) if h.figures else [])
        for g in h.graces:  # (first: a slur from a grace note to its main note starts before it ends)
            e.graces.append(Event(onset, g[0].dur, chord=g, pitches=spelled[id(g)]))
            self.slurs.apply(e.graces[-1], where)
        if h.tremolo2:
            role, strokes = h.tremolo2
            if role == 'start':
                self.tremolo = Span('tremolo', strokes=min(strokes, 4))
                e.spans.append((self.tremolo, 'start'))
            elif self.tremolo:
                e.spans.append((self.tremolo, 'stop'))
                self.tremolo = None
        self.slurs.apply(e, where)
        return e

    def place_marks(self, m, out, dyn, words, placed, end):
        """Marks between notes (hairpin ends, dynamics after the last note): their time is interpolated from x between
        events and barlines."""
        pts = [(m.xa, F(0))] + placed + [(m.xb, end)]

        def at(x):
            lo = max((p for p in pts if p[0] <= x), key=lambda p: p[0], default=pts[0])
            hi = min((p for p in pts if p[0] > x), key=lambda p: p[0], default=(m.xb, end))
            t = lo[1] + (hi[1] - lo[1]) * F(x - lo[0]) / F(hi[0] - lo[0]) if hi[0] > lo[0] else lo[1]
            return F(round(float(t) * 16), 16)  # snap to 64th notes
        out.marks += [dynamic_mark(d, at(d[0])) for d in dyn]
        out.marks += [text_mark(w, F(0)) for w in words]
        self.lines.add(m, out, at)

    def check_lengths(self, mn, m, by_voice, totals, mlen, main):
        """A voice may stop early or start late (Finale layers, Sibelius voices): wrong when no voice fills the measure, or
        when one is overfull. Noted for `report_lengths`, which hears all the parts."""
        full = any(t == mlen for t in totals.values())
        wrong = []
        for v, t in totals.items():
            if t > mlen or (t != mlen and not full and v == main and not (self.pickup and mn == 1)
                            and self.short.get(mn) != t):
                wrong.append((t, f"{f' (voice {v})' if len(totals) > 1 else ''}  "
                                 f"events={[(k, round(x)) for k, x, _ in by_voice[v]]}"))
        self.lengths.append(Lengths(m.where, mlen, F(m.printed[0] * 4, m.printed[1]) if m.printed else mlen, wrong, any(k == 'c' for k, _, _ in m.events),
                                    not m.filler and all(k == 'r' and o.invisible for k, _, o in m.events)))

    def endings(self):
        """Endings: consecutive measures under one bracket (a bracket without a number continues the one before it, across
        a system break). One drawn without a hook at its end (usually the last) is left open."""
        groups = []  # [key, numbers, closed, [(ScoreMeasure, index)], printed]
        for out, mn, (key, nums, closed, printed) in self.voltas:
            g = groups[-1] if groups else None
            if g and (g[0] == key or (nums is None and not g[2])) and g[3][-1][1] + 1 == mn:
                g[3].append((out, mn))
                g[0], g[2] = key, closed
            elif nums is not None:
                groups.append([key, nums, closed, [(out, mn)], printed])
        for _, nums, closed, ms, printed in groups:
            nums = ','.join(str(n) for n in nums)
            ms[0][0].endings.append((nums, 'start', printed))
            ms[-1][0].endings.append((nums, 'stop' if closed else 'discontinue', printed))


@dataclass(eq=False, slots=True)
class Lengths:
    """How long a staff's measure is."""
    where: str
    mlen: F  # by its meter, or its content
    printed: F  # by its meter
    wrong: list  # [(length, text)] of the voices it doesn't fit
    notes: bool  # whether it has any
    blank: bool  # nothing printed on it


def report_lengths(staves, names, log):
    """The warnings about measures whose notes don't add up. `staves`: [[Lengths]], one list per staff. A length all the
    parts agree on (`lengths_by_content`) is one warning: the meter or a barline is in question, not the notes; a part that
    doesn't agree is another; a staff printed blank while others play is one for all its measures."""
    runs = []  # [first measure, last, staff's index or None, where, name, text]

    def note(mn, staff, where, name, text):
        last = next((r for r in reversed(runs) if r[2] == staff), None)
        if last and last[1] == mn - 1 and last[4:] == [name, text]:
            last[1] = mn
        else:
            runs.append([mn, mn, staff, where, name, text])
    alone = []  # (staff's index, warning)
    for mn in range(1, max(map(len, staves), default=0) + 1):
        here = [(i, ms[mn - 1]) for i, ms in enumerate(staves) if mn <= len(ms)]
        playing = [m for _, m in here if m.notes]
        mlen, printed = here[0][1].mlen, here[0][1].printed
        if mlen != printed:
            note(mn, None, playing[0].where, 'most parts' if any(m.wrong for m in playing) else 'all parts',
                 f"duration {mlen} != {printed}")
        elif not playing and len(here) > 1 and all(m.wrong for _, m in here):
            note(mn, None, here[0][1].where, 'all parts', f"duration 0 != {mlen}")  # (nothing read)
            continue
        for i, m in here:
            if m.blank and playing:
                # (a system's last measure alone, left blank, has been given a hidden rest: no warning)
                if m.wrong or any(r[2] == i and r[1] == mn - 1 for r in runs):
                    note(mn, i, m.where, names[i], 'nothing printed on this staff')
                continue
            alone += [(i, f"{m.where} {names[i]} m{mn}: duration {t} != {m.mlen}{text}") for t, text in m.wrong]
    for a, b, _, where, name, text in runs:
        log(f"{where} {name} m{a}{f'-{b}' if b > a else ''}: {text}")
    for _, text in sorted(alone, key=lambda w: w[0]):
        log(text)


def make_score(parts, title, log, names, abbrevs, braces=(), groups=()):
    """The `Score` of `parts` ([[Measure]], one list per staff, see `common.build`). `braces`: lists of indices that are the
    staves of one part (a keyboard's); `groups`: [Group] of staves, single ones included (a bracket around one
    instrument)."""
    untie_pitch_changes(parts)
    boxed_numbers(parts)
    check_onsets(parts, names, log)
    pickup, short, split = short_measures(parts)
    lengths_by_content(parts, pickup, short)
    tempo_on_top(parts)
    marks = resolve(parts)
    breaks = source_breaks(parts)
    writers = [StaffWriter(parts, pi, names[pi], pickup, short, split, breaks, log) for pi in range(len(parts))]
    staves = [w.measures() for w in writers]
    report_lengths([w.lengths for w in writers], names, log)
    if staves:
        add_jumps(marks, parts, staves[0])
    out, part_of = [], {}  # index of a staff -> that of its part
    for pi in range(len(parts)):
        if pi in part_of:
            continue
        own = next((list(b) for b in braces if pi in b), [pi])
        for i in own:
            part_of[i] = len(out)
        out.append(ScorePart(names[own[0]], abbrevs[own[0]], [staves[i] for i in own]))
    return Score(title, out, [replace(g, staves=sorted({part_of[i] for i in g.staves})) for g in groups])
