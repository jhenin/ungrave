"""Program-independent parts shared by the backends.

A backend reads its PDF into per-system data (one dict per staff, see `build`), made of
`Note` chords, rests, barlines, signatures, lyrics and expressions. Everything from there on
(measure assembly, beams, lyric alignment, ties, music21 output) is common.

Tolerances given in points are those of Encore's 16pt staff (4pt staff space); functions that
take a `u` argument scale them by u = staff space / 4.
"""
import collections
import copy
import contextlib
import functools
import os
import re
import tempfile
import zipfile
from fractions import Fraction as F

DIATONIC = 'CDEFGAB'
# bottom staff line of each clef
CLEF_BOTTOM = {'treble': ('E', 4), 'treble8': ('E', 3), 'treble8va': ('E', 5), 'treble15ma': ('E', 6), 'bass': ('G', 2),
               'bass8': ('G', 1), 'alto': ('F', 3), 'tenor': ('D', 3), 'soprano': ('C', 4),
               'mezzo': ('A', 3), 'baritone': ('B', 2),
               # percussion: positions as in the treble clef; a one-line staff (`percussion1`, written with
               # <staff-lines>1) is read as a five-line staff whose middle line is its line, written as the bottom line
               # (E4: MusicXML counts a staff's lines from the bottom; MuseScore reads it so, see `unpitched`)
               'percussion': ('E', 4), 'percussion1': ('A', 3)}
PERCUSSION = ('percussion', 'percussion1')


def note_name(clef, steps):
    """(step, octave) of the note `steps` diatonic steps above the bottom line of `clef`."""
    base = CLEF_BOTTOM[clef]
    idx = DIATONIC.index(base[0]) + base[1] * 7 + steps
    return DIATONIC[idx % 7], idx // 7


@functools.lru_cache(maxsize=None)
def key_signature(fifths):
    """The music21 key signature of `fifths`, to look things up in, not to put in a score: one object per key, as
    music21 takes long to work out its altered notes, for each object anew."""
    from music21 import key
    return key.KeySignature(fifths)


def page_drawings(page):
    """`page.get_drawings()`, extracted once per page object."""
    if not hasattr(page, '_ungrave_drawings'):
        page._ungrave_drawings = page.get_drawings()
    return page._ungrave_drawings


def m21_clef(name):
    from music21 import clef
    if name == 'treble15ma':
        c = clef.TrebleClef()
        c.octaveChange = 2
        return c
    return {'treble': clef.TrebleClef, 'treble8': clef.Treble8vbClef, 'treble8va': clef.Treble8vaClef,
            'bass': clef.BassClef, 'bass8': clef.Bass8vbClef, 'alto': clef.AltoClef,
            'tenor': clef.TenorClef, 'soprano': clef.SopranoClef, 'mezzo': clef.MezzoSopranoClef,
            'baritone': clef.CBaritoneClef, 'percussion': clef.PercussionClef,
            'percussion1': clef.PercussionClef}[name]()


class UnsupportedPDF(Exception):
    """The PDF can't be converted: no backend recognises it, or its music can't be read."""


class Glyph:
    __slots__ = ('c', 'x', 'y', 'size', 'font', 'bbox')

    def __init__(self, c, x, y, size, font, bbox):
        self.c, self.x, self.y, self.size, self.font, self.bbox = c, x, y, size, font, bbox

    def __repr__(self):
        return f"{self.c}@({self.x:.1f},{self.y:.1f})"


# ornament (articulation value of the glyph tables) -> music21 expression (MusicXML <ornaments>)
ORNAMENTS = {'trill': 'Trill', 'mordent': 'Mordent', 'inverted-mordent': 'InvertedMordent', 'turn': 'Turn',
             'inverted-turn': 'InvertedTurn'}
# technical marks (MusicXML <technical>): articulation value -> music21 articulation
TECHNICAL = {'up-bow': 'UpBow', 'down-bow': 'DownBow', 'harmonic': 'Harmonic'}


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


class Note:
    """One notehead. `steps` = diatonic steps above the bottom staff line; `kind` = black/half/whole/breve."""

    def __init__(self, g, kind, steps):
        self.g, self.x, self.y = g, g.x, g.y
        self.kind = kind
        self.steps = steps
        self.acc = None
        self.ficta = False  # `acc` printed above the note (musica ficta): for this note only
        self.clef = None  # the clef in force at the note (None: the measure's)
        self.dots = 0
        self.stem = None  # (x, yend, dir)
        self.beams = 0
        self.dur = None
        self.tie_start = False
        self.tie_stop = False
        self.slur = None
        self.slur_start = 0  # number of slurs starting / ending on this note (backends that output slurs)
        self.slur_stop = 0
        self.slur_keys_start = []  # the arcs (keys) of slurs starting / ending here, when both ends are known
                                   # (a dashed slur's is ('dashed', key))
        self.slur_keys_stop = []
        self.lyrics = {}
        self.tuplet = None
        self.artic = []
        self.chord = [self]
        self.beam_rects = []
        self.all_beams = []  # every beam its stem ends at, those of the neighbouring staff's chords too
        self.cross = False  # in a beam joining chords of two staves
        self.home = 0  # printed on another staff than its voice's: that staff's offset (`vector.cross_staff_beams`)
        self.beam_types = []
        self.grace = False  # a small notehead (grace note, or cue note)
        self.cue = False  # a cue note (small, in its measure's time: `vector.parse_staff`)
        self.slash = False  # a grace chord's slash across its stem (acciaccatura)
        self.shape = None  # notehead shape other than the usual one (MusicXML <notehead>: 'x', 'diamond'...)
        self.graces = []  # the grace chords just before this chord (on its first head), in order
        self.tremolo = 0  # strokes of a measured tremolo across its stem
        self.tremolo2 = None  # a two-note tremolo: ('start' | 'stop', strokes between the two notes' stems)
        self.figures = []  # figured bass (on the chord's first head): [(fraction of the note, figures)]


class Staff:
    def __init__(self, yb, x0, x1):
        self.yb, self.x0, self.x1 = yb, x0, x1
        self.clef = None
        self.clefchanges = []  # (x, clef) of the clefs after the opening one
        self.key = 0
        self.items = []  # notes/rests

    def clef_at(self, x):
        """The clef in force at x: the last one drawn before it."""
        return next((c for cx, c in reversed(self.clefchanges) if cx < x), self.clef)

    @property
    def center(self):
        return self.yb - 8


def near(a, b, tol):
    return abs(a - b) <= tol


BASE_DUR = {'longa': F(16), 'breve': F(8), 'whole': F(4), 'half': F(2), 'black': F(1)}


def set_beam_types(chords):
    """Beam types per level from the beam polygons each chord touches (h.beam_rects, primary first):
    begin/continue/end, or hooks for single-stem stubs."""
    members = collections.defaultdict(list)
    for ch in chords:
        for r in ch[0].beam_rects:
            members[id(r)].append(ch[0])
    for ch in chords:
        h0 = ch[0]
        for lvl, r in enumerate(h0.beam_rects, 1):
            mem = sorted(members[id(r)], key=lambda h: h.x)
            sx = h0.stem[0]
            if len(mem) == 1:
                typ = ('partial', 'right') if (r.x0 + r.x1) / 2 > sx else ('partial', 'left')
            elif h0 is mem[0]:
                typ = ('start', None)
            elif h0 is mem[-1]:
                typ = ('stop', None)
            else:
                typ = ('continue', None)
            for h in ch:
                h.beam_types.append(typ)


def grace_note(pitches, ch):
    """The music21 grace note (or chord) of the grace chord `ch`, spelled `pitches` [(step, octave, alter,
    Note)]: its written value, beams as printed, its slash (acciaccatura) as printed."""
    from music21 import beam as _beam, chord, note, pitch  # noqa: F401
    if len(pitches) == 1:
        step, octv, alter, _ = pitches[0]
        n = note.Note(f"{step}{octv}", quarterLength=ch[0].dur)
        if alter:
            n.pitch.accidental = pitch.Accidental(alter)
    else:
        n = chord.Chord([f"{s}{o}" for s, o, _, _ in pitches], quarterLength=ch[0].dur)
        for pp, (_, _, al, _) in zip(n.pitches, pitches):
            if al:
                pp.accidental = pitch.Accidental(al)
    set_noteheads(n, pitches)
    g = n.getGrace()
    g.duration.slash = bool(ch[0].slash)
    for typ, direction in ch[0].beam_types:
        g.beams.append(typ, direction)
    return g


def set_noteheads(n, pitches):
    """Notehead shapes other than the usual one (`Note.shape`) on the music21 note or chord `n`, spelled
    `pitches` [(step, octave, alter, Note)]."""
    for sub, (_, _, _, h) in zip(getattr(n, 'notes', None) or [n], pitches):
        if h.shape:
            sub.notehead = h.shape


def tuplet_duration(dur, tup):
    """A music21 Duration of `dur` quarters in the tuplet `tup` = (actual, normal): its written value with
    the tuplet as printed (10 32nds in the time of 8), not the simplest ratio music21 would infer from the
    duration alone (5:4)."""
    from music21 import duration
    actual, normal = tup[0], tup[1]
    d = duration.Duration(quarterLength=dur * F(actual, normal))  # the written value
    if d.type in ('inexpressible', 'complex') or d.tuplets:
        # (no single written value: a tuplet misread, or a value it can't hold) the duration alone, as music21
        # infers it
        return duration.Duration(quarterLength=dur)
    t = duration.Tuplet(actual, normal, d.type)
    t.durationActual = duration.DurationTuple(d.type, d.dots, d.quarterLength)
    t.durationNormal = duration.DurationTuple(d.type, d.dots, d.quarterLength)
    d.appendTuplet(t)
    return d


def apply_tuplet(chs, n):
    """Scale the durations of the chords `chs` for an n-tuplet."""
    normal = 1 << (n.bit_length() - 1)
    for ch in chs:
        for h in ch:
            h.dur = h.dur * F(normal, n)
            h.tuplet = (n, normal)


def align_lyrics(syl, heads, cost, log, where):
    """Assign syllables to notes, keeping their order (DP minimising the total `cost(syl, head)`).
    `syl`: dicts with text, hy_after (hyphen after it), optionally hy_before (hyphen before the
    first syllable, continued from the previous system) and verse number `v`.
    Returns False if there are more syllables than notes."""
    if len(syl) > len(heads):
        return False
    INF = float('inf')
    nS, nN = len(syl), len(heads)
    f = [[INF] * (nN + 1) for _ in range(nS + 1)]
    f[0] = [0.0] * (nN + 1)
    for i in range(1, nS + 1):
        for j in range(i, nN + 1):
            f[i][j] = min(f[i][j - 1], f[i - 1][j - 1] + cost(syl[i - 1], heads[j - 1]))
    j = nN
    for i in range(nS, 0, -1):
        while f[i][j] == f[i][j - 1] and j > i:
            j -= 1
        h = heads[j - 1]
        s_ = syl[i - 1]
        before = syl[i - 2]['hy_after'] if i > 1 else s_.get('hy_before', False)
        after = s_['hy_after']
        sy = {(False, False): 'single', (False, True): 'begin', (True, True): 'middle', (True, False): 'end'}[(before, after)]
        h.lyrics[s_['v']] = (s_['text'], sy)
        if cost(s_, h) > 30:
            log(f"{where}: lyric {s_['text']!r} placed {cost(s_, h):.0f}pt from its note")
        j -= 1
    return True


def read_hairpins(page, u=1.0):
    """Hairpins: two long, slightly slanted stroked segments sharing one end (the tip), each its own
    path or item. Tip on the left = crescendo, on the right = diminuendo.
    Returns a list of (x_left, x_right, y_tip, kind)."""
    segs = []
    for d in page_drawings(page):
        if d["type"] != 's':
            continue
        for it in d["items"]:
            if it[0] == 'l':
                a, b = it[1], it[2]
                if abs(b.x - a.x) > 15 * u and 0.5 * u < abs(b.y - a.y) < abs(b.x - a.x) / 4:
                    segs.append((a, b))
    out, used = [], set()
    for i, (a1, b1) in enumerate(segs):
        for j in range(i + 1, len(segs)):
            if i in used or j in used:
                continue
            a2, b2 = segs[j]
            tip = next((p for p in (a1, b1) for q in (a2, b2) if abs(p.x - q.x) < 0.5 * u and abs(p.y - q.y) < 0.5 * u), None)
            if tip is None:
                continue
            e1 = b1 if tip is a1 else a1
            e2 = b2 if (abs(a2.x - tip.x) < 0.5 * u and abs(a2.y - tip.y) < 0.5 * u) else a2
            if abs(e1.x - e2.x) > 1.5 * u or abs(e1.y - e2.y) < 2 * u:
                continue  # open ends must be vertically aligned and apart
            used.update((i, j))
            kind = 'crescendo' if tip.x < e1.x else 'diminuendo'
            out.append((min(tip.x, e1.x), max(tip.x, e1.x), tip.y, kind))
    return out


class Log(list):
    """The warnings of a conversion (strings), with `geometry` (see `geometry`) to locate them."""
    geometry = None
    assessment = None  # [(place "pN sM", dict)]: the self-assessment of each system (vector.assess_system)


def geometry(allsys, parts, names):
    """Where things are printed, to mark warnings on the source pages: 'systems' {(page, sysno): box}
    and 'measures' {(part name, measure number as in the warnings): [(page, box)...]} (a braced part
    has a box per staff), and 'hides_staves': whether some systems leave out staves (empty ones).
    Boxes are (x0, y0, x1, y1) in PDF points."""
    systems = {}
    for sy in allsys:
        for sd in sy:
            if sd.get('filler'):
                continue
            st, k = sd['staff'], (sd['page'], sd['sysno'])
            b = systems.get(k)
            systems[k] = (st.x0, st.top, st.x1, st.yb) if b is None else \
                (min(b[0], st.x0), min(b[1], st.top), max(b[2], st.x1), max(b[3], st.yb))
    measures = collections.defaultdict(list)
    for pi, ms in enumerate(parts):
        for mn, m in enumerate(ms, 1):
            if m.get('box'):
                measures[(names[pi], mn)].append((m['page'], m['box']))
    hides = any(sd.get('filler') for sy in allsys for sd in sy)
    return {'systems': systems, 'measures': dict(measures), 'hides_staves': hides}


def build(systems_all, log, nparts=4):
    """Turn parsed systems into per-part measure lists.

    Each system is a list of per-staff dicts with: staff (Staff with x0, x1, key, clef), bars
    (barline x positions, the last one closing the staff), chords, rests, times [(x, num, den[, symbol])],
    keychanges [(x, fifths)], dyn [(x, name[, placement])], words [(x, text[, kind])],
    hairpins [(kind, xl, xr[, placement[, text]])] (placement: 'above'/'below' the staff, None = reader's
    default; kind 'crescendo'/'diminuendo', or 'dashes' for a dashed line after `text`, e.g. "rit. - - -"),
    page, sysno (from 1), and optionally `part` (part index, default: position in the system),
    `barstyles` {x: style} and `bar_fermatas` {x: 'fermata' | 'fermata-below'} (a fermata over a barline)."""
    parts = [[] for _ in range(nparts)]
    curkey = [0] * nparts
    times = [None] * nparts  # current time signature of each part
    def last_empty(sd):
        # nothing between the staff's last two barlines
        bars = sd['bars']
        if len(bars) < 2:
            return False
        a, b = bars[-2], bars[-1]
        return not any(a - 1 <= x < b - 1 for x in [ch[0].x for ch in sd['chords']] + [r['x'] for r in sd['rests']])

    for sysdata in systems_all:
        # an empty space after the last barline is a measure only if another staff has music there (a part
        # resting without a printed rest); empty in every staff it is a cautionary key/time area
        trailing = all(last_empty(sd) for sd in sysdata)
        for pi_, sd in enumerate(sysdata):
            pi = sd.get('part', pi_)
            st = sd['staff']
            bars = sd['bars']
            # measure boundaries: start = after clef/key/time area
            starts = [st.x0] + bars[:-1] if bars else [st.x0]
            ends = bars if bars else [st.x1]
            items = [('c', ch[0].x, ch) for ch in sd['chords']] + [('r', r['x'], r) for r in sd['rests']]
            time = times[pi]
            # a dashed line ending after a barline but before the measure's first note ends the measure
            # before it (MuseScore draws it up to the next note)
            for k, hp in enumerate(sd['hairpins']):
                if hp[0] != 'dashes':
                    continue
                mi = next((i for i, (a, b) in enumerate(zip(starts, ends)) if a - 1 <= hp[2] < b - 1), None)
                if mi and not any(starts[mi] - 1 <= it[1] <= hp[2] for it in items):
                    sd['hairpins'][k] = (hp[0], hp[1], ends[mi - 1] - 1.5) + tuple(hp[3:])
            for mi, (a, b) in enumerate(zip(starts, ends)):
                ts = [t for t in sd['times'] if a - 2 <= t[0] < b]
                if ts:
                    time = times[pi] = (ts[0][1], ts[0][2]) + tuple(ts[0][3:])
                ev = sorted([it for it in items if a - 1 <= it[1] < b - 1], key=lambda it: it[1])
                if not ev and mi == len(starts) - 1 and mi > 0:
                    if trailing:
                        continue  # empty space after the last barline (e.g. cautionary key/time change)
                    # a measure left blank while other staves play (LilyPond): an invisible measure rest
                    ev = [('r', a + 0.5, dict(x=a + 0.5, y=0, dur=F(0), glyph='blank', invisible=True))]
                reps = sd.get('repeats', {})
                if not ev and mi == 0 and 'forward' in reps.get(b, ()):
                    continue  # a start-repeat barline after the clef and key: not a measure
                # a volta (ending) bracket over the middle of the measure: (bracket key, numbers, closed)
                volta = next((((sd['page'], sd['sysno'], v[0]), v[2], v[3]) for v in sysdata[0].get('voltas', ())
                              if v[0] - 2 <= (a + b) / 2 <= v[1] + 2), None)
                dyn = [d for d in sd['dyn'] if a - 10 <= d[0] < b - 10]
                words = [w for w in sd.get('words', []) if (a - 10 <= w[0] < b - 10) or (mi == 0 and w[0] < a)]
                kc = [k for x, k in sd['keychanges'] if a - 2 <= x < b - 2]
                if mi == 0:
                    curkey[pi] = st.key
                if kc:
                    curkey[pi] = kc[-1]
                # hairpin end points falling in this measure: (x, hairpin id, 0=start / 1=stop)
                # (one ending on the system's closing barline, continued on the next system, or just past it,
                # within a staff space (MuseScore's "cresc." line): the last measure's)
                last = mi == len(starts) - 1
                hpp = [(x_, id(hp), k_) for hp in sd['hairpins'] for k_, x_ in enumerate(hp[1:3])
                       if a - 1 <= x_ < (b + max(1, getattr(st, 'sp', 0)) if last else b - 1)]
                # (a dashed line continued from the previous system: see to_music21)
                hpc = {id(hp) for hp in sd['hairpins'] if len(hp) > 5 and hp[5]}
                hpk = {id(hp): (hp[0], hp[3] if len(hp) > 3 else None, hp[4] if len(hp) > 4 else None)
                       for hp in sd['hairpins']}
                if sd.get('time_on_change'):
                    prev = next((m['meter'] for m in reversed(parts[pi])), None)
                    show = time if prev is None or prev != time else None
                else:
                    show = time if ts or not parts[pi] else None
                parts[pi].append(dict(hp_points=hpp, hp_kind=hpk, hp_cont=hpc, xa=a, xb=b, events=ev, time=show, key=curkey[pi],
                                      clef=st.clef_at(a), dyn=dyn, words=words, meter=time, newsys=(mi == 0),
                                      barstyle=sd.get('barstyles', {}).get(b),
                                      # its closing barline doesn't cross the staff (Mensurstrich)
                                      open_bar=any(abs(b - x_) < 1 for x_ in sd.get('mensur', ())),
                                      bar_fermata=sd.get('bar_fermatas', {}).get(b),
                                      repeat_start='forward' in reps.get(a, ()), repeat_end='backward' in reps.get(b, ()),
                                      volta=volta,
                                      page=sd['page'], where=f"p{sd['page']} s{sd['sysno']}",
                                      # where the measure is printed (None for a hidden staff's filler)
                                      box=None if sd.get('filler') else (a, st.top, b, st.yb)))
                # a multi-measure rest (`multi` measures under one bar): the measures after its first one, each a
                # measure rest
                multi = next((o.get('multi') for k, _, o in ev if k == 'r' and o.get('multi')), None)
                if multi and len(ev) == 1:
                    m0 = parts[pi][-1]
                    m0['multi'] = multi
                    for _ in range(multi - 1):
                        r = dict(ev[0][2], multi=None)
                        parts[pi].append(dict(m0, events=[('r', r['x'], r)], time=None, newsys=False, dyn=[], words=[],
                                              hp_points=[], barstyle=None, bar_fermata=None, repeat_start=False,
                                              repeat_end=False, multi=None))
                    m_last = parts[pi][-1]
                    m_last.update(barstyle=m0['barstyle'], bar_fermata=m0['bar_fermata'], repeat_end=m0['repeat_end'])
                    if multi > 1:
                        m0.update(barstyle=None, bar_fermata=None, repeat_end=False)
    return parts


def _plain(d):
    """`d` (quarters) is one note value, dotted or not (no tuplet)."""
    return any(d == F(2) ** k * f for k in range(-6, 5) for f in (1, F(3, 2), F(7, 4)))


def carry_over(parts):
    """A note printed across a barline that doesn't cross its staff (Mensurstriche, an early-music edition's
    barlines between the staves): its measure is overfull and the next one short, each by the part of the note
    after the barline. That part goes to the next measure as a note tied from the first part (MusicXML measures
    add up). Per voice, in order: a measure overfull by d whose last event is a chord or rest longer than d (both parts
    plain note values) carries d over when the measures after it then add up: the next one lacks exactly d (or
    is empty), or is itself overfull, and so on, through open barlines (a carried note may push the next
    measure's last note across its barline, a breve may cover the next measure)."""
    def dur(k, o):
        return o['dur'] if k == 'r' else o[0].dur

    def mlen(m):
        return F(m['meter'][0] * 4, m['meter'][1])

    def voice(m, v):
        return [e for e in m['events'] if voice_of(e[0], e[2]) == v]

    def splits(m, ev, over):
        # the measure's last event can carry `over` across its closing barline
        if not m.get('open_bar') or not ev:
            return False
        k, _, ch = ev[-1]
        if k == 'r':
            return ch['dur'] > over and _plain(over) and _plain(ch['dur'] - over)
        return k == 'c' and not ch[0].tuplet and not ch[0].grace and ch[0].dur > over \
            and _plain(over) and _plain(ch[0].dur - over)

    def fits(ms, j, v, c):
        # measure j, receiving `c` quarters from the one before, adds up (carrying its own surplus on)
        if j >= len(ms) or not ms[j]['meter']:
            return False
        ev = voice(ms[j], v)
        tot = sum(dur(k, o) for k, _, o in ev) + c
        if tot == mlen(ms[j]):
            return True
        return tot > mlen(ms[j]) and splits(ms[j], ev, tot - mlen(ms[j])) and fits(ms, j + 1, v, tot - mlen(ms[j]))

    for ms in parts:
        for i, m in enumerate(ms[:-1]):
            if not m.get('open_bar') or not m['meter']:
                continue
            for v in sorted({voice_of(k, o) for k, _, o in m['events']}):
                ev = voice(m, v)
                over = sum(dur(k, o) for k, _, o in ev) - mlen(m)
                if over <= 0 or not splits(m, ev, over) or not fits(ms, i + 1, v, over):
                    continue
                ch = ev[-1][2]
                if ev[-1][0] == 'r':
                    # (a rest printed across the barline: a rest on each side of it)
                    ch['dur'] -= over
                    nxt = ms[i + 1]
                    nxt['events'].insert(0, ('r', nxt['xa'] + 0.5, dict(ch, dur=over)))
                    continue
                first = ch[0].dur - over
                cont = []
                for h in ch:
                    c = copy.copy(h)
                    c.dur, c.dots = over, 0
                    c.tie_stop, c.tie_start = True, h.tie_start
                    c.slur_start, c.slur_keys_start = 0, []
                    h.slur_stop, h.slur_keys_stop = 0, []
                    c.lyrics, c.artic, c.graces, c.figures = {}, [], [], []
                    c.beams, c.beam_rects, c.beam_types, c.acc, c.tremolo, c.tremolo2 = 0, [], [], None, 0, None
                    h.dur, h.tie_start = first, True
                    cont.append(c)
                for c in cont:
                    c.chord = cont
                # figures over the part after the barline go with it
                figs = ch[0].figures
                cont[0].figures = [((f * (first + over) - first) / over, fg) for f, fg in figs
                                   if f * (first + over) >= first]
                ch[0].figures = [(f * (first + over) / first, fg) for f, fg in figs if f * (first + over) < first]
                nxt = ms[i + 1]
                nxt['events'].insert(0, ('c', nxt['xa'] + 0.5, cont))


def measured_symbols(parts):
    """A time symbol (C, cut C) whose measures hold twice its usual length in every part, through a run of
    measures under it, means that length (an early-music edition: cut C over a breve per measure, 4/2): the
    measures' meter becomes it, the symbol is kept. Judged on each part's measures with music: most of them
    (60%) hold twice the length, far more (3x) than hold the usual one."""
    def fullest(m):
        tot = collections.defaultdict(F)
        for k, _, o in m['events']:
            tot[voice_of(k, o)] += o['dur'] if k == 'r' else o[0].dur
        return max(tot.values(), default=F(0))
    n = min((len(ms) for ms in parts), default=0)
    mi = 0
    while mi < n:
        met = parts[0][mi]['meter']
        run = mi
        while run < n and all(ms[run]['meter'] == met for ms in parts):
            run += 1
        if run == mi:
            mi += 1
            continue
        if met and len(met) > 2 and met[2] in ('cut', 'common'):
            nominal = F(met[0] * 4, met[1])
            # (each part's measures: a misreading in one part doesn't hide what the others hold)
            lens = [fullest(ms[k]) for k in range(mi, run) for ms in parts]
            lens = [x for x in lens if x]
            double = sum(1 for x in lens if x == 2 * nominal)
            if len(lens) >= 2 and double >= 0.6 * len(lens) and double > 3 * sum(1 for x in lens if x == nominal):
                new = (int(nominal), 2)  # (twice the length, in half notes)
                for ms in parts:
                    for k in range(mi, run):
                        ms[k]['meter'] = new + tuple(ms[k]['meter'][2:])
                        if ms[k]['time']:
                            ms[k]['time'] = new + tuple(ms[k]['time'][2:])
        mi = run


def fill_unmetered(parts):
    """Measures without a time signature (unmetered music, e.g. an early-music edition: senza misura) last
    as long as their fullest voice, over all parts (a measure holding only a rest takes the others'
    length): such a measure gets that length as its meter and is marked `senza`. A part whose measure
    is shorter is then reported by the duration check. A measure empty in every part (nothing read)
    takes the previous one's length, else 4 quarters."""
    last = F(4)
    for mi in range(max((len(ms) for ms in parts), default=0)):
        ms_ = [ms[mi] for ms in parts if mi < len(ms) and ms[mi]['meter'] is None]
        if not ms_:
            continue
        best = F(0)
        for m in ms_:
            if len(m['events']) == 1 and m['events'][0][0] == 'r':
                continue
            tot = collections.defaultdict(F)
            for k, _, o in m['events']:
                tot[voice_of(k, o)] += o['dur'] if k == 'r' else o[0].dur
            best = max([best] + list(tot.values()))
        if not best:  # rests only, or nothing at all
            best = max((m['events'][0][2]['dur'] for m in ms_ if m['events']), default=last)
        last = best
        for m in ms_:
            m['meter'] = (int(best * 8), 32)
            m['senza'] = True


def check_onsets(parts, names, log, tol=1.0):
    """Events printed at the same x on the staves of a system start at the same time (the composite rhythm
    of the system): warns where two staves disagree, naming the place. Uses voice 1 of the measures it
    fills (onset = the durations before it), hidden staves' filler measures left out; `tol` in points."""
    for mi in range(max((len(ms) for ms in parts), default=0)):
        cols = []  # (x, onset, part index)
        where = None
        for pi, ms in enumerate(parts):
            if mi >= len(ms):
                continue
            m = ms[mi]
            if m.get('box', True) is None or not m['meter']:
                continue
            ev = [(x, k, o) for k, x, o in m['events'] if voice_of(k, o) == 1]
            durs = [o['dur'] if k == 'r' else o[0].dur for x, k, o in ev]
            if not ev or sum(durs) != F(m['meter'][0] * 4, m['meter'][1]) \
                    or (len(ev) == 1 and ev[0][1] == 'r'):
                continue
            t = F(0)
            for (x, k, o), d in zip(ev, durs):
                cols.append((x, t, pi))
                t += d
            where = where or m['where']
        cols.sort()
        for (x1, t1, p1), (x2, t2, p2) in zip(cols, cols[1:]):
            if x2 - x1 <= tol and p1 != p2 and t1 != t2:
                log(f"{where} {names[p1]}/{names[p2]} m{mi + 1}: notes at x{x1:.0f} start at {t1} and {t2}")
                break


def voice_of(kind, obj):
    """Voice number of an event (chord: list of Notes, rest: dict); 1 unless a backend set one."""
    return obj.get('voice', 1) if kind == 'r' else getattr(obj[0], 'voice', 1)


def lone_voice_run(ev, mlen):
    """The voice-2 chords of a measure's events `ev` (lasting `mlen` quarters) that are voice 1 (see
    `single_voice_runs`), or []. Changes nothing."""
    if len({voice_of(k, o) for k, _, o in ev}) != 2:
        return []

    def dur(k, o):
        return o['dur'] if k == 'r' else o[0].dur
    v1 = [e for e in ev if voice_of(e[0], e[2]) == 1]
    v2 = [e for e in ev if voice_of(e[0], e[2]) == 2]
    short = mlen - sum(dur(k, o) for k, _, o in v1)
    together = [x for _, x, _ in v1 if any(abs(x - x2) < 3 for _, x2, _ in v2)]
    if short <= 0 or not together:
        return []
    lead = [e for e in v2 if e[1] < min(together) - 3]
    trail = [e for e in v2 if e[1] > max(together) + 3]
    for run, nb in ((lead, v2[len(lead)] if len(lead) < len(v2) else None),
                    (trail, v2[-len(trail) - 1] if 0 < len(trail) < len(v2) else None)):
        if not run or any(k != 'c' for k, _, _ in run):
            continue
        total = sum(dur(k, o) for k, _, o in run)
        # it fills voice 1 exactly, or fits in it and is another stream than voice 2 next to it
        # (not the same note values continuing)
        other_stream = nb is not None and dur(nb[0], nb[2]) not in {dur(k, o) for k, _, o in run}
        if total == short or (total < short and other_stream):
            return run
    return []


def single_voice_runs(parts):
    """A voice may enter or leave mid-measure (Sibelius): until the first place where two voices sound
    together (and after the last one), the measure has one voice, whatever its stems say. The voice-2
    chords before (or after) that place are voice 1 when they fill voice 1's gap exactly, or fit in it
    and are not just voice 2's note values continuing (`lone_voice_run`)."""
    for ms_ in parts:
        for m in ms_:
            for _, _, o in lone_voice_run(m['events'], F(m['meter'][0] * 4, m['meter'][1])):
                for h in o:
                    h.voice = 1


def voices_by_rhythm(parts):
    """The voices of a measure, read from its stems and rests, checked on its length:
    - two voices that never sound together and last the measure between them are one (stems turned mid-measure);
    - a voice too long for the measure: its beams across two staves are a third voice; otherwise, when it is the only
      one, its stemless notes and its others, or its stems up and down, if those then fit, one fills the measure and
      notes of both stand side by side (a held note beside the moving voice).
    A staff that falls short because chords printed on it belong to the neighbouring staff's voice (`Note.home`) gets
    hidden rests in their place."""
    def dur(e):
        return e[2]['dur'] if e[0] == 'r' else e[2][0].dur

    def put(e, v):
        if e[0] == 'r':
            e[2]['voice'] = v
        else:
            for h in e[2]:
                h.voice = v
    for pi, ms in enumerate(parts):
        for mi, m in enumerate(ms):
            ev = m['events']
            if not ev or not m['meter'] or m.get('senza') or m.get('box', True) is None:
                continue
            mlen = F(m['meter'][0] * 4, m['meter'][1])
            by = collections.defaultdict(list)
            for e in ev:
                by[voice_of(e[0], e[2])].append(e)
            for v in list(by):
                cross = [e for e in by[v] if e[0] == 'c' and e[2][0].cross]
                if cross and len(cross) < len(by[v]) and sum(map(dur, by[v])) > mlen:
                    for e in cross:
                        put(e, 3)
                    by[v] = [e for e in by[v] if e not in cross]
                    by[3] += cross
                    # (an arc between two equal notes the beam stood between is their tie, not a slur)
                    left = [e[2] for e in by[v] if e[0] == 'c']
                    for a, b in zip(left, left[1:]):
                        keys = set(a[0].slur_keys_start) & set(b[0].slur_keys_stop)
                        if len(a) == len(b) == len(keys) == 1 and a[0].steps == b[0].steps and a[0].clef == b[0].clef \
                                and b[0].acc in (None, a[0].acc):
                            k = keys.pop()
                            a[0].slur_keys_start.remove(k)
                            b[0].slur_keys_stop.remove(k)
                            a[0].slur_start, b[0].slur_stop = a[0].slur_start - 1, b[0].slur_stop - 1
                            a[0].tie_start = b[0].tie_stop = True
            xs = sorted(e[1] for e in ev)
            if len(by) == 2 and sum(map(dur, ev)) == mlen and all(b - a > 3 for a, b in zip(xs, xs[1:])):
                for e in ev:
                    put(e, 1)
            elif len(by) == 1 and sum(map(dur, ev)) > mlen and all(e[0] == 'c' for e in ev):
                bare = [e for e in ev if not e[2][0].stem]
                up = [e for e in ev if e[2][0].stem and e[2][0].stem[2] < 0]
                down = [e for e in ev if e[2][0].stem and e[2][0].stem[2] > 0]
                for one, two in ((up, down + bare), (up + bare, down)):
                    beside = any(abs(a[1] - b[1]) < 1.4 * a[2][0].w for a in one for b in two)
                    if beside and max(sum(map(dur, one)), sum(map(dur, two))) == mlen:
                        for e in one:
                            put(e, 1)
                        for e in two:
                            put(e, 2)
                        break
    for pi, ms in enumerate(parts):
        for mi, m in enumerate(ms):
            away = [(x, o) for k, x, o in m['events'] if k == 'c' and o[0].home]
            for home in {o[0].home for _, o in away}:
                other = parts[pi + home][mi] if 0 <= pi + home < len(parts) and mi < len(parts[pi + home]) else None
                if not other or not other['meter']:
                    continue
                mlen = F(other['meter'][0] * 4, other['meter'][1])
                tot = collections.defaultdict(F)
                for e in other['events']:
                    tot[voice_of(e[0], e[2])] += dur(e)
                # (each at its onset in its own voice: in a gap only if the staff's voice has come just that far)
                gone, at = [], collections.defaultdict(F)
                for e in m['events']:
                    v = voice_of(e[0], e[2])
                    if e[0] == 'c' and e[2][0].home == home:
                        gone.append((e[1], at[v], e[2][0]))
                    at[v] += dur(e)
                if mlen in tot.values():
                    continue
                for v in sorted(tot) or [1]:
                    evs = [(x, d, None) for x, d in ((e[1], dur(e)) for e in other['events'] if voice_of(e[0], e[2]) == v)]
                    t, fill = F(0), []
                    for x, d, h in sorted(evs + gone, key=lambda e: e[0]):
                        if h is None:
                            t += d
                        elif t == d:
                            fill.append((x, h))
                            t += h.dur
                    if t == mlen:
                        other['events'] += [('r', x, dict(x=x, y=0, w=0, dur=h.dur, glyph='', voice=v,
                                                          tuplet=h.tuplet, invisible=True)) for x, h in fill]
                        other['events'].sort(key=lambda e: e[1])
                        break


def fix_ties(parts):
    # propagate cross-system/same-pitch tie stops: next note (of the same voice) after a tie_start with same steps
    for ms in parts:
        prev = {}
        for m in ms:
            for kind, x, obj in m['events']:
                v = voice_of(kind, obj)
                if kind == 'r':
                    prev[v] = None
                    continue
                if prev.get(v) is not None:
                    for a in prev[v]:
                        if a.tie_start:
                            for h in obj:
                                if h.steps == a.steps:
                                    h.tie_stop = True
                prev[v] = obj


def numbered(ch):
    """The notes of a chord, each with its rank from the left among those on its staff position (a cluster may have G flat
    and G natural side by side: each has its own tie)."""
    seen = collections.Counter()
    rank = {}
    for h in sorted(ch, key=lambda h: h.x):
        rank[id(h)] = seen[h.steps]
        seen[h.steps] += 1
    return [(rank[id(h)], h) for h in ch]


def untie_pitch_changes(parts):
    """A 'tie' whose second note carries a printed accidental giving another pitch than the first note
    is a slur between two notes on the same staff position (e.g. A natural -> A flat)."""
    from music21 import key
    for ms in parts:
        tied = {}
        for m in ms:
            keyalt = {p_.step: p_.alter for p_ in key_signature(m['key']).alteredPitches}
            measure_acc = {}
            for kind, x, obj in m['events']:
                if kind != 'c':
                    continue
                for n, h in numbered(obj):
                    step, octv = note_name(h.clef or m['clef'], h.steps)
                    k = (step, octv)
                    kt = k + (n,)
                    if h.tie_stop and kt in tied:
                        alter, a = tied[kt]
                        if h.acc is not None and h.acc != alter:
                            a.tie_start = h.tie_stop = False
                            a.slur_start += 1
                            h.slur_stop += 1
                    if h.acc is not None and not h.ficta:
                        measure_acc[k] = h.acc
                    alter = h.acc if h.ficta else measure_acc.get(k, keyalt.get(step, 0))
                    if h.tie_stop and kt in tied:
                        alter = tied[kt][0]
                        measure_acc[k] = alter
                    if h.tie_start:
                        tied[kt] = (alter, h)


def boxed_numbers(parts):
    """Numbers in boxes are rehearsal marks (1, 2, 3...) or measure numbers (Capella): measure numbers when most of them
    are the number of the measure they stand in (one off, after an upbeat), or grow as the measures do from one to the
    next (a count going on from elsewhere). Measure numbers are removed."""
    marks = sorted({(i, int(w[1])) for ms in parts for i, m in enumerate(ms, 1) for w in m['words']
                    if len(w) > 2 and w[2] == 'rehearsal' and w[1].isdigit()})
    counted = {k for k, (i, n) in enumerate(marks) if n in (i - 1, i)}
    for k in range(1, len(marks)):
        (i0, n0), (i1, n1) = marks[k - 1], marks[k]
        if i1 - i0 == n1 - n0 > 0:
            counted |= {k - 1, k}
    if 2 * len(counted) > len(marks):
        for ms in parts:
            for m in ms:
                m['words'] = [w for w in m['words']
                              if not (len(w) > 2 and w[2] == 'rehearsal' and w[1].isdigit())]


def to_music21(parts, title, log, group=None, names=None, abbrevs=None, slurs=False, braces=(), groups=()):
    """music21 Score of `parts` (see build). Events with several voices (`voice_of`) are written as
    music21 Voices. `braces`: lists of part indices that are the staves of one part (e.g. keyboard).
    `group`: one staff group (dict: symbol, staves = part indices, barthrough) of two staves or more;
    `groups`: any number of them, single parts included (e.g. a bracket around one instrument)."""
    from music21 import (stream, note, chord, meter, key, tie, dynamics, metadata, pitch, expressions,
                         spanner, articulations, bar, tempo, duration, layout)
    untie_pitch_changes(parts)
    boxed_numbers(parts)
    check_onsets(parts, names or [f'P{i + 1}' for i in range(len(parts))], log)
    in_brace = {i for b in braces for i in b}
    names = names or ['Soprano', 'Contralto', 'Tenor', 'Bass']
    abbrevs = abbrevs or [n[0] for n in names]
    sc = stream.Score()
    sc.metadata = metadata.Metadata(title=title)
    dash_texts = []  # ((part, measure, offset), text) of the dashed lines
    figured = []  # figured bass of a note: [(offset in the note or None, figures)], written by write_musicxml
    ornaments = []  # (note, music21 ornament): added after the accidentals are made
    open_endings = set()  # (measure number, ending numbers) of endings without a hook at their end
    bar_fermatas = []  # (part, measure number, fermata type) of fermatas over a measure's closing barline
    # an upbeat: the first measure is short in every part (and not empty) -> measure 0, implicit
    def first_len(ms):
        ev = ms[0]['events'] if ms else []
        tot = collections.defaultdict(F)
        for k, _, o in ev:
            tot[voice_of(k, o)] += o['dur'] if k == 'r' else o[0].dur
        return max(tot.values(), default=F(0)), F(ms[0]['meter'][0] * 4, ms[0]['meter'][1]) if ms else F(0)
    lens = [first_len(ms) for ms in parts if ms]
    lens = [(got, full) for got, full in lens if got > 0]  # (a hidden staff's filler rests last 0)
    pickup = bool(lens) and all(got < full for got, full in lens) and len({got for got, _ in lens}) == 1
    pickup_len = lens[0][0] if pickup else None
    # measures as short as printed, in every part: {measure number: length}. The upbeat, and a measure split in two
    # by a barline (a double barline at a key change, Sibelius numbering both halves): two consecutive measures,
    # each equally short in every part with music, together as long as one measure of their meter
    short = {1: pickup_len} if pickup else {}
    split2 = set()  # second halves of split measures: numbered like the first half with an X, implicit (not counted)
    nmeas = min((len(ms) for ms in parts if ms), default=0)
    for i in range(1 if pickup else 0, nmeas - 1):
        pair = [(first_len(ms[i:]), first_len(ms[i + 1:])) for ms in parts if ms]
        pair = [(a_, b_) for a_, b_ in pair if a_[0] > 0 or b_[0] > 0]
        if pair and all(a_[0] > 0 and b_[0] > 0 for a_, b_ in pair) \
                and len({(a_[0], b_[0]) for a_, b_ in pair}) == 1 and len({a_[1] for a_, _ in pair} | {b_[1] for _, b_ in pair}) == 1:
            (la, full), (lb, _) = pair[0]
            if la < full and lb < full and la + lb == full and i + 1 not in short:
                short[i + 1], short[i + 2] = la, lb
                split2.add(i + 2)
    # tempo marks are system marks: written once, in the top part (readers show them where they place system
    # marks; one in another part is shown again there). The source may print one over each staff group.
    if parts and parts[0]:
        for mn in range(max(len(ms) for ms in parts)):
            marks = [w for ms in parts if mn < len(ms) for w in ms[mn]['words'] if len(w) > 2 and w[2] == 'tempo']
            for ms in parts:
                if mn < len(ms):
                    ms[mn]['words'] = [w for w in ms[mn]['words'] if not (len(w) > 2 and w[2] == 'tempo')]
            seen = set()
            for w in sorted(marks):
                if w[3] not in seen and mn < len(parts[0]):
                    seen.add(w[3])
                    parts[0][mn]['words'].append(w)
    # the source's line and page breaks: measure number -> 'system' or 'page' (any part starting a system)
    breaks = {}
    for ms in parts:
        for mn, m in enumerate(ms, 1):
            if m['newsys'] and mn > 1:
                kind = 'page' if m['page'] != ms[mn - 2]['page'] else 'system'
                if breaks.get(mn) != 'page':
                    breaks[mn] = kind
    for pi, ms in enumerate(parts):
        anchors = {}
        p = (stream.PartStaff if pi in in_brace else stream.Part)(id=f"{names[pi]}-{pi}" if pi in in_brace else names[pi])
        p.partName = names[pi]
        p.partAbbreviation = abbrevs[pi]
        prevkey = None
        prevclef = None
        was_hidden = False
        tied = {}
        open_slurs = []
        open_trem = []  # (the TremoloSpanner of a two-note tremolo started)
        last_dashes, cont_of = None, {}  # the part's last dashed line; continuation -> the line it extends

        def apply_slurs(n, chd, p=p, open_slurs=open_slurs, pi=pi):
            """The slurs ending and starting on the music21 note `n` of the chord `chd` (in the measure
            `m`, number `mn`, being written). `open_slurs`: [(arc key or None, Slur)]: an end whose arc is
            known closes that arc's slur; the others close the oldest open slur without a key, else the
            oldest (slurs continued across a system break, ties turned into slurs)."""
            keys = [k for hh in chd for k in hh.slur_keys_stop]
            for _ in range(sum(hh.slur_stop for hh in chd)):
                i = next((j for j, (k, _) in enumerate(open_slurs) if k is not None and k in keys), None)
                if i is not None:
                    keys.remove(open_slurs[i][0])
                else:
                    # (rather one begun on this system or the last)
                    free = [j for j, (k, _) in enumerate(open_slurs) if k is None]
                    i = next((j for j in free if open_slurs[j][1].since >= system - 1),
                             free[0] if free else 0 if open_slurs else None)
                if i is None:
                    log(f"{m['where']} {names[pi]} m{mn}: slur end without a start")
                    continue
                open_slurs.pop(i)[1].addSpannedElements(n)
            starts = [k for hh in chd for k in hh.slur_keys_start]
            for j in range(sum(hh.slur_start for hh in chd)):
                sl = spanner.Slur(n)
                p.insert(0, sl)
                key = starts[j] if j < len(starts) else None
                if isinstance(key, tuple):  # ('dashed', arc)
                    sl.style.lineType = 'dashed'
                sl.since = system  # (the system it starts on: see below)
                open_slurs.append((key, sl))
        volta_measures = []  # (Measure, (bracket key, numbers, closed)) in order
        system = 0
        for mn, m in enumerate(ms, 1):
            if m['newsys']:
                system += 1
                # a slur ends on its system or the next one, or the one after (an arc across a whole system is not
                # read): one still open then lost its end, and would take that of a later slur
                for e in [e for e in open_slurs if e[1].since < system - 2]:
                    log(f"{names[pi]}: slur without an end")
                    p.remove(e[1])
                    open_slurs.remove(e)
            M = stream.Measure(number=(mn - 1 if pickup else mn) - sum(1 for k in split2 if k <= mn))
            if mn in split2:
                M.numberSuffix = 'X'
            if m['time']:
                # (an additive numerator is written as printed, 2+3+2+3/8)
                beats = m['time'][3] if len(m['time']) > 3 and m['time'][3] else m['time'][0]
                ts_ = meter.TimeSignature(f"{beats}/{m['time'][1]}")
                if len(m['time']) > 2 and m['time'][2]:
                    ts_.symbol = m['time'][2]
                M.append(ts_)
            if m.get('senza') and mn == 1:
                ts_ = meter.SenzaMisuraTimeSignature()  # (written hidden: see write_musicxml)
                M.append(ts_)
            lines_ = None
            if m['clef'] != prevclef:
                M.append(m21_clef(m['clef']))
                if 'percussion1' in (m['clef'], prevclef):
                    # (a one-line staff: written in the measure's <staff-details>)
                    lines_ = layout.StaffLayout(staffLines=1 if m['clef'] == 'percussion1' else 5)
                    M.insert(0, lines_)
                prevclef = m['clef']
            if m['key'] != prevkey:
                M.append(key.KeySignature(m['key']))
                prevkey = m['key']
            ks = key_signature(m['key'])
            keyalt = {p_.step: p_.alter for p_ in ks.alteredPitches}
            measure_acc = {}
            mlen = F(m['meter'][0] * 4, m['meter'][1])
            xt = []
            ev = m['events']
            dyn_list = sorted(m['dyn'])
            words_list = sorted(m['words'])
            # pitches in x order over all voices (accidentals hold for the whole staff)
            spelled = {}
            # (a chord printed on the neighbouring staff, in this one's voice, follows the accidentals of that staff, and
            # this staff's notes those of the chords printed on it)
            away = {}  # id(chord) -> the accidentals in force on its staff

            def printed(pj, home, x1):
                out = []
                mj = parts[pj][mn - 1] if 0 <= pj < len(parts) and mn <= len(parts[pj]) else None
                for k_, x_, o_ in mj['events'] if mj else ():
                    if k_ == 'c' and o_[0].home == home and x_ < x1:
                        out += [(x_, note_name(h_.clef or mj['clef'], h_.steps), h_.acc) for h_ in o_
                                if h_.acc is not None and not h_.ficta]
                return out
            visits = [(pj, -d_) for pj, d_ in ((pi - 1, -1), (pi + 1, 1)) if printed(pj, -d_, 1e9)]
            for kind, x, obj in ev:
                if kind != 'c':
                    continue
                if obj[0].home:
                    near_acc = sorted(printed(pi + obj[0].home, 0, x) + printed(pi, obj[0].home, x),
                                      key=lambda a: a[0])
                    away[id(obj)] = {k_: a_ for _, k_, a_ in near_acc}
                own_acc = measure_acc
                for pj, d_ in visits:
                    for xa, k_, a_ in printed(pj, d_, x):
                        if xa > max((x2 for k2, x2, o2 in ev if k2 == 'c' and x2 < x and any(
                                h2.acc is not None and note_name(h2.clef or m['clef'], h2.steps) == k_ for h2 in o2)),
                                    default=-1):
                            own_acc[k_] = a_
                if obj[0].home:
                    measure_acc = away[id(obj)]
                for chd in obj[0].graces + [obj]:  # (grace notes come first: their accidentals hold too)
                    pitches = []
                    for n, h in numbered(chd):
                        step, octv = note_name(h.clef or m['clef'], h.steps)
                        k = (step, octv)
                        kt = k + (n,)
                        if h.acc is not None and not h.ficta:
                            measure_acc[k] = h.acc
                        alter = h.acc if h.ficta else measure_acc.get(k, keyalt.get(step, 0))
                        if h.tie_stop and kt in tied:
                            alter = tied[kt]
                            measure_acc[k] = alter
                        if h.tie_start:
                            tied[kt] = alter
                        pitches.append((step, octv, alter, h))
                    spelled[id(chd)] = pitches
                measure_acc = own_acc
            vids = sorted({voice_of(k_, o_) for k_, _, o_ in ev}) or [1]
            multi = len(vids) > 1
            totals = {}
            # the timeline comes from the fullest voice (voice 1 may be a few sparse notes, Capella); the
            # other voices are placed on it by x
            raw = {v: sum((o['dur'] if k_ == 'r' else o[0].dur) for k_, _, o in ev if voice_of(k_, o) == v) for v in vids}
            ref_v = max(vids, key=lambda v: (raw[v], -v))
            first_t = []  # (x, onset) of the reference voice's events
            voices_ = {}

            def hidden_rest(C, at, dur):
                # in note values MusicXML can write (whole, dotted half, half...), largest first
                while dur > 0:
                    q = next(v for v in (F(4), F(3), F(2), F(3, 2), F(1), F(3, 4), F(1, 2), F(3, 8), F(1, 4),
                                         F(3, 16), F(1, 8), F(1, 16), F(1, 32), F(1, 64)) if v <= dur or v == F(1, 64))
                    q = min(q, dur)
                    r_ = note.Rest(quarterLength=q)
                    r_.style.hideObjectOnPrint = True
                    C.insert(float(at), r_)
                    at, dur = at + q, dur - q
            for vi in [ref_v] + [v for v in vids if v != ref_v]:
                C = stream.Voice(id=str(vi)) if multi else M
                vev = [e for e in ev if voice_of(e[0], e[2]) == vi]
                total = F(0)
                only_rest = len(vev) == 1 and vev[0][0] == 'r' and (not multi or vev[0][2]['dur'] >= mlen)
                for kind, x, obj in vev:
                    if vi != ref_v and not only_rest:
                        # a later voice may start after the measure start or pause (Finale layers: hidden
                        # rests): its onset is that of the first voice's event at the same x, if any
                        near_ = [p_ for p_ in first_t if abs(p_[0] - x) < 8] or \
                            [p_ for p_ in xt if abs(p_[0] - x) < 2]  # (of any voice already placed)
                        if near_:
                            # (a note shifted by a head width for a unison/second may stand at the
                            # first voice's next event: keep the voice's own time when one matches it)
                            xn, t_on = min(near_, key=lambda p_: abs(p_[0] - x))
                            if any(t_ == total for _, t_ in near_) or any(abs(e[1] - xn) < abs(x - xn) for e in vev):
                                # (nor does it wait for an event at which another note of its own voice stands)
                                t_on = total
                            if t_on > total:
                                hidden_rest(C, total, t_on - total)
                                total = t_on
                    if vi == ref_v and kind == 'c' and obj[0].clef and obj[0].clef != prevclef and not obj[0].home:
                        # a clef change inside the measure, before the first note it applies to
                        M.insert(float(total), m21_clef(obj[0].clef))
                        prevclef = obj[0].clef
                    # grace notes first: a slur from a grace note to its main note starts before it ends
                    graces_m21 = []
                    if kind == 'c':
                        for gch in obj[0].graces:
                            gn = grace_note(spelled[id(gch)], gch)
                            if slurs:
                                apply_slurs(gn, gch)
                            graces_m21.append(gn)
                    if kind == 'r':
                        # (a whole-measure rest of the upbeat lasts the upbeat)
                        dur = short.get(mn, mlen) if only_rest else obj['dur']
                        n = note.Rest(quarterLength=dur)
                        if obj.get('tuplet') and not only_rest:
                            n.duration = tuplet_duration(dur, obj['tuplet'])
                        if only_rest and mn not in short:
                            n.fullMeasure = True
                        if only_rest and (m.get('multi') or 0) > 1:
                            # (written as printed: one bar for its measures, `<multiple-rest>`)
                            mmr = spanner.MultiMeasureRest(n, useSymbols=False)
                            mmr.numRests = m['multi']
                            p.insert(0, mmr)
                        if obj.get('invisible'):
                            n.style.hideObjectOnPrint = True
                        if obj.get('fermata'):
                            fe = expressions.Fermata()
                            fe.type = 'upright' if obj['fermata'] == 'fermata' else 'inverted'
                            n.expressions.append(fe)
                    else:
                        pitches = spelled[id(obj)]
                        dur = obj[0].dur
                        if len(pitches) == 1:
                            step, octv, alter, h = pitches[0]
                            n = note.Note(f"{step}{octv}", quarterLength=dur)
                            n.pitch.accidental = None
                            if alter:
                                n.pitch.accidental = pitch.Accidental(alter)
                        else:
                            n = chord.Chord([f"{s}{o}" for s, o, _, _ in pitches], quarterLength=dur)
                            for pp, (s, o, al, h) in zip(n.pitches, pitches):
                                if al:
                                    pp.accidental = pitch.Accidental(al)
                        if obj[0].tuplet:
                            n.duration = tuplet_duration(dur, obj[0].tuplet)
                        set_noteheads(n, pitches)
                        if obj[0].home:
                            # (printed on the neighbouring staff: `<staff>`, see write_musicxml)
                            n.id = f"{STAFF_MARK}{'up' if obj[0].home < 0 else 'down'}-{id(n)}"
                        if obj[0].cue:
                            for sub in [n] + list(getattr(n, 'notes', ())):
                                sub.style.noteSize = 'cue'
                        if (obj[0].clef or m['clef']) in PERCUSSION and obj[0].stem:
                            # (stems as printed: a reader's default for a percussion staff is its drum set's, or
                            # down on a one-line staff, MuseScore; pitched staves are left to the readers' rules)
                            n.stemDirection = 'up' if obj[0].stem[2] < 0 else 'down'

                        def tie_of(h):
                            if h.tie_start and h.tie_stop:
                                return tie.Tie('continue')
                            if h.tie_start:
                                return tie.Tie('start')
                            if h.tie_stop:
                                return tie.Tie('stop')
                        if len(pitches) == 1:
                            n.tie = tie_of(pitches[0][3])
                        else:
                            for sub, (_, _, _, hh) in zip(n.notes, pitches):
                                sub.tie = tie_of(hh)
                        h = obj[0]
                        for a in h.artic:
                            if a == 'accent':
                                n.articulations.append(articulations.Accent())
                            elif a == 'tenuto':
                                n.articulations.append(articulations.Tenuto())
                            elif a == 'staccato':
                                n.articulations.append(articulations.Staccato())
                            elif a == 'staccatissimo':
                                n.articulations.append(articulations.Staccatissimo())
                            elif a == 'marcato':
                                n.articulations.append(articulations.StrongAccent())
                            elif a == 'breath':
                                n.articulations.append(articulations.BreathMark())
                            elif a in ('caesura', 'caesura-single'):
                                c_ = articulations.Caesura()
                                if a == 'caesura-single':
                                    c_.placement = 'single'  # (music21 has no kinds: see write_musicxml)
                                n.articulations.append(c_)
                            elif a == 'falloff':
                                n.articulations.append(articulations.Falloff())
                            elif a == 'arpeggio':
                                n.expressions.append(expressions.ArpeggioMark())
                            elif a in TECHNICAL:
                                n.articulations.append(getattr(articulations, TECHNICAL[a])())
                            elif a in ('fermata', 'fermata-below'):
                                # music21's default type is 'inverted' (below the note)
                                fe = expressions.Fermata()
                                fe.type = 'upright' if a == 'fermata' else 'inverted'
                                n.expressions.append(fe)
                            elif a in ORNAMENTS:
                                # (added after makeAccidentals: music21 would print the accidental of the
                                # ornament's auxiliary note, a guess the source doesn't show, and count it)
                                ornaments.append((n, getattr(expressions, ORNAMENTS[a])()))
                        if getattr(h, 'tremolo', 0):
                            tr = expressions.Tremolo()
                            tr.numberOfMarks = min(h.tremolo, 4)
                            n.expressions.append(tr)
                        if getattr(h, 'tremolo2', None):
                            role, marks = h.tremolo2
                            if role == 'start':
                                ts = expressions.TremoloSpanner(n)
                                ts.numberOfMarks = min(marks, 4)
                                p.insert(0, ts)
                                open_trem[:] = [ts]
                            elif open_trem:
                                open_trem.pop().addSpannedElements(n)
                            # (each note half its printed value: a 2:1 time modification, no bracket)
                            for t in n.duration.tuplets:
                                t.bracket, t.tupletActualShow = False, None
                        for typ, direction in h.beam_types:
                            n.beams.append(typ, direction)
                        for v, (t, sy) in sorted(h.lyrics.items()):
                            n.addLyric(t, lyricNumber=v, applyRaw=True)
                            n.lyrics[-1].syllabic = sy
                        if slurs:
                            apply_slurs(n, obj)
                    if vi == ref_v:
                        # texts and dynamics go with the reference voice's timeline
                        while words_list and words_list[0][0] <= x + 8:
                            M.insert(float(total), _text_element(words_list.pop(0), expressions, tempo, duration))
                        while dyn_list and dyn_list[0][0] <= x + 8:
                            M.insert(float(total), _dynamic(dyn_list.pop(0), dynamics))
                    figs = obj.get('figures') if kind == 'r' else obj[0].figures
                    if figs:
                        # a placeholder text before the note, replaced by its <figured-bass> (music21 has no writer)
                        C.insert(float(total), expressions.TextExpression(f'{FIGURE_MARK}{len(figured)}'))
                        figured.append(figure_times(figs, F(n.quarterLength).limit_denominator(64)))
                    for gn in graces_m21:
                        C.insert(float(total), gn)
                    C.insert(float(total), n)
                    xt.append((x, total))
                    if vi == ref_v:
                        first_t.append((x, total))
                    total += F(n.quarterLength).limit_denominator(64)
                totals[vi] = total
                if multi:
                    if total < mlen:
                        hidden_rest(C, total, mlen - total)
                    voices_[vi] = C
            for vi in sorted(voices_):
                M.insert(0, voices_[vi])
            total = max(totals.values()) if multi else totals[vids[0]]
            # marks between notes (hairpin ends, dynamics after the last note): time offset
            # interpolated from x between event onsets / barlines
            pts = [(m['xa'], F(0))] + [(x_, t_) for x_, t_ in xt] + [(m['xb'], total)]

            def x_to_offset(xh):
                lo = max((p_ for p_ in pts if p_[0] <= xh), key=lambda p_: p_[0], default=pts[0])
                hi = min((p_ for p_ in pts if p_[0] > xh), key=lambda p_: p_[0], default=(m['xb'], total))
                t = lo[1] + (hi[1] - lo[1]) * F(xh - lo[0]) / F(hi[0] - lo[0]) if hi[0] > lo[0] else lo[1]
                return F(round(float(t) * 16), 16)  # snap to 64th notes
            for d_ in dyn_list:
                M.insert(float(x_to_offset(d_[0])), _dynamic(d_, dynamics))
            for xh, hid, k_ in m['hp_points']:
                t = x_to_offset(xh)
                anc = spanner.SpannerAnchor()
                M.insert(float(t), anc)
                if hid in m.get('hp_cont', ()) and (k_ == 1 or last_dashes is not None):
                    # a dashed line continued from the previous system: it extends the part's last one
                    if k_ == 0:
                        cont_of[hid] = last_dashes
                    elif hid in cont_of:
                        anchors[cont_of[hid]][2] = anc
                        continue
                    else:
                        cont_of[hid] = None
                    if cont_of[hid] is not None:
                        continue
                anchors.setdefault(hid, [m['hp_kind'][hid], None, None, None])[1 + k_] = anc
                if k_ == 0:
                    anchors[hid][3] = (mn, t)
                    if m['hp_kind'][hid][0] == 'dashes':
                        last_dashes = hid
            for w in words_list:
                M.insert(0, _text_element(w, expressions, tempo, duration))
            if m.get('barstyle'):
                M.rightBarline = bar.Barline(m['barstyle'])
            if m.get('repeat_end'):
                M.rightBarline = bar.Repeat(direction='end')
            if m.get('bar_fermata'):
                if M.rightBarline is None:
                    M.rightBarline = bar.Barline('regular')
                M.rightBarline.pause = expressions.Fermata()
                M.rightBarline.pause.type = 'upright' if m['bar_fermata'] == 'fermata' else 'inverted'
                bar_fermatas.append((pi, str(M.number), M.rightBarline.pause.type))  # (music21 doesn't write it)
            if m.get('repeat_start'):
                M.leftBarline = bar.Repeat(direction='start')
            if m.get('volta'):
                volta_measures.append((M, m['volta']))
            full = any(tv == mlen for tv in totals.values())
            if pickup and mn == 1:
                M.paddingLeft = float(mlen - max(totals.values()))
            for vi, tv in totals.items():
                # a voice may stop early or start late (Finale layers, Sibelius voices, padded with hidden
                # rests): an error when no voice fills the measure, or when one is overfull
                if tv > mlen or (tv != mlen and not full and vi == ref_v and not (pickup and mn == 1)
                                 and short.get(mn) != tv):
                    vev = [(k, round(x)) for k, x, o in ev if voice_of(k, o) == vi]
                    log(f"{m['where']} {names[pi]} m{mn}: duration {tv} != {mlen}"
                        f"{f' (voice {vi})' if multi else ''}  events={vev}")
            if mn in breaks:
                M.insert(0, layout.PageLayout(isNew=True) if breaks[mn] == 'page' else layout.SystemLayout(isNew=True))
            # a staff left out of its system in the source (only rests there): not printed from here on
            hidden = 'box' in m and m['box'] is None
            if hidden != was_hidden:
                if lines_ is not None:
                    lines_.hidden = hidden
                else:
                    M.insert(0, layout.StaffLayout(hidden=hidden))
                was_hidden = hidden
            p.append(M)
        # endings: consecutive measures under one bracket (a bracket without a number continues the one
        # before it, across a system break)
        groups_v = []
        for M_, (key_, nums, closed) in volta_measures:
            g = groups_v[-1] if groups_v else None
            if g and (g['key'] == key_ or (nums is None and not g['closed'])) \
                    and g['measures'][-1].number + 1 == M_.number:
                g['measures'].append(M_)
                g['key'], g['closed'] = key_, closed
            elif nums is not None:
                groups_v.append(dict(key=key_, nums=nums, closed=closed, measures=[M_]))
        for g in groups_v:
            p.insert(0, spanner.RepeatBracket(g['measures'], number=','.join(str(n) for n in g['nums'])))
            if not g['closed']:
                open_endings.add((str(g['measures'][-1].number), ','.join(str(n) for n in g['nums'])))
        for _, sl in open_slurs:
            if len(sl.getSpannedElements()) < 2:
                log(f"{names[pi]}: slur without an end")
                p.remove(sl)
        for (kind_, place, text), a1, a2, when in anchors.values():
            if a1 is None or a2 is None:
                log(f"{names[pi]}: incomplete {kind_} {'line' if kind_ == 'dashes' else 'hairpin'}")
                continue
            if kind_ == 'dashes':
                hp = spanner.Line(a1, a2, lineType='dashed', startTick='none', endTick='none')
                dash_texts.append(((pi,) + when, text or ''))
            else:
                hp = (dynamics.Crescendo if kind_ == 'crescendo' else dynamics.Diminuendo)(a1, a2)
            if place:
                hp.placement = place
            p.insert(0, hp)
        sc.append(p)
    ps = list(sc.parts)
    for b in braces:
        # one part on several staves: music21 writes PartStaffs in a brace StaffGroup as one <part>
        sg = layout.StaffGroup([ps[i] for i in b], name=names[b[0]], abbreviation=abbrevs[b[0]],
                               symbol='brace', barTogether=True)
        sc.insert(0, sg)
    for g in ([group] if group and len(group['staves']) > 1 else []) + list(groups):
        sg = layout.StaffGroup([ps[i] for i in g['staves']], name=g.get('name'), symbol=g['symbol'],
                               barTogether=g['barthrough'])
        sc.insert(0, sg)
    # texts of the dashed lines in the order their starts appear in the file (see write_musicxml)
    sc.dash_texts = [t for _, t in sorted(dash_texts, key=lambda d: d[0])]
    sc.pending_ornaments = ornaments  # (added by write_musicxml after the accidentals)
    sc.bar_fermatas = bar_fermatas
    sc.figured_bass = figured
    sc.open_endings = open_endings
    return sc


STAFF_MARK = 'ungrave-staff-'  # (the id of a note printed on the staff above or below its voice's)
FIGURE_MARK = 'ungrave-figured-bass:'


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


def figured_bass_xml(columns, divisions):
    """The <figured-bass> elements of one note: `columns` from figure_times."""
    out = []
    for dur, figs in columns:
        el = '<figured-bass>'
        for prefix, num, suffix in figs:
            el += '\n        <figure>'
            if prefix:
                el += f'\n          <prefix>{prefix}</prefix>'
            if num:
                el += f'\n          <figure-number>{num}</figure-number>'
            if suffix:
                el += f'\n          <suffix>{suffix}</suffix>'
            el += '\n        </figure>'
        if dur is not None:
            el += f'\n        <duration>{round(dur * divisions)}</duration>'
        out.append(el + '\n      </figured-bass>')
    return '\n      '.join(out)


def figured_bass(xml, figured):
    """Replace the placeholder directions of to_music21 with the notes' <figured-bass> elements."""
    if not figured:
        return xml
    divs = [(m.start(), int(m.group(1))) for m in re.finditer(r'<divisions>(\d+)</divisions>', xml)]

    def repl(mo):
        d = max((d for d in divs if d[0] < mo.start()), default=(0, 10080))[1]
        return figured_bass_xml(figured[int(mo.group(1))], d)
    return re.sub(r'<direction\b[^>]*>\s*<direction-type>\s*<words\b[^>]*>' + re.escape(FIGURE_MARK)
                  + r'(\d+)</words>\s*</direction-type>(?:\s*<(?:offset|staff|voice)\b[^>]*>[^<]*</\w+>)*\s*</direction>',
                  repl, xml)


def _text_element(w, expressions, tempo, duration):
    """music21 object for a words entry (x, text[, kind[, extra[, placement]]]): kind None = text expression,
    'rehearsal' = rehearsal mark, 'tempo' = metronome mark with extra = (beat type, dots, number), or a
    metric modulation with extra = (old beat type, dots, None, new beat type, dots)."""
    kind = w[2] if len(w) > 2 else None
    if kind == 'rehearsal':
        return expressions.RehearsalMark(w[1])
    if kind == 'tempo' and len(w[3]) == 5:  # a metric modulation: (old type, dots, None, new type, dots)
        mm = tempo.MetricModulation()
        mm.oldMetronome = tempo.MetronomeMark(referent=duration.Duration(type=w[3][0], dots=w[3][1]))
        mm.newMetronome = tempo.MetronomeMark(referent=duration.Duration(type=w[3][3], dots=w[3][4]))
        mm.placement = 'above'
        return mm
    if kind == 'tempo':
        typ, dots, num = w[3]
        mm = tempo.MetronomeMark(number=num, referent=duration.Duration(type=typ, dots=dots))
        mm.placement = 'above'
        if w[1]:
            mm.text = w[1]  # written by music21 as a separate direction: joined in tempo_directions
        return mm
    te = expressions.TextExpression(w[1])
    if len(w) > 4 and w[4]:
        te.placement = w[4]
    return te


HEADER_FIELDS = ('title', 'subtitle', 'composer', 'arranger', 'lyricist')


def _dynamic(d, dynamics):
    """music21 Dynamic from a (x, name[, placement]) tuple."""
    dy = dynamics.Dynamic(d[1])
    if len(d) > 2 and d[2]:
        dy.placement = d[2]
    return dy


def page_layout(page, sp, extent=None):
    """Page geometry of a PyMuPDF `page` for write_musicxml: size, staff space `sp` (all in pt) and
    margins (left, top, right, bottom) from `extent`, the box of what the conversion keeps of the page
    (`vector.kept_extent`: not footers, printer's marks...), else from the extent of everything drawn on the page
    (Encore). Give it a page with music: a title page's margins are those of its few lines of text."""
    import pymupdf
    W, H = page.rect.width, page.rect.height
    if extent is not None:
        x0, y0, x1, y1 = extent
        return dict(width=W, height=H, sp=sp, margins=(max(0, x0), max(0, y0), max(0, W - x1), max(0, H - y1)))
    box = pymupdf.Rect()
    for _, bb in page.get_bboxlog():
        r = pymupdf.Rect(bb)
        if r not in page.rect + (-0.1, -0.1, 0.1, 0.1):
            continue  # (crossing the page's edge: a printer's crop or registration mark, drawn outside the trimmed page)
        b = r & page.rect
        if not b.is_empty and b.width < 0.99 * W:  # skip page-sized backgrounds
            box |= b
    if box.is_empty:
        box = page.rect
    return dict(width=W, height=H, sp=sp, margins=(box.x0, box.y0, W - box.x1, H - box.y1))


@contextlib.contextmanager
def indexed_spanners():
    """While music21 writes a score: its look-up of an element's spanners, which goes through every spanner of the
    score for each note (a time growing with notes x slurs: 6 s for a quartet), done with an index of each bundle's
    spanners by element, rebuilt when the bundle's size changes. Same result, in the same order. Writing doesn't
    change what a spanner spans."""
    from music21.spanner import SpannerBundle
    plain = SpannerBundle.getBySpannedElement
    indexes = {}  # id of a bundle -> (bundle, number of spanners, {id of an element: its spanners})

    def look_up(self, element):
        hit = indexes.get(id(self))
        if hit is None or hit[1] != len(self._storage):
            by_element = {}
            for sp in self._storage:
                for e in {id(e) for e in sp.spannerStorage._elements}:
                    by_element.setdefault(e, []).append(sp)
            # (the bundle kept: an id is reused once its object is gone)
            hit = indexes[id(self)] = (self, len(self._storage), by_element)
        return self.__class__(hit[2].get(id(element), []))
    SpannerBundle.getBySpannedElement = look_up
    try:
        yield
    finally:
        SpannerBundle.getBySpannedElement = plain


def write_musicxml(sc, dst, info, log, page=None):
    """Add metadata and header credits from `info` (title, subtitle, composer, arranger, lyricist),
    then write `sc` to `dst` without music21's re-notation. `page` (from page_layout) sets the page
    size, margins and staff size; without it, readers use their own defaults."""
    from music21 import metadata, layout
    if page:
        k = 10 / page['sp']  # tenths per pt
        W, H = round(page['width'] * k), round(page['height'] * k)
        ml, mt, mr, mb = (round(v * k) for v in page['margins'])
        sc.insert(0, layout.ScoreLayout(
            scalingMillimeters=round(4 * page['sp'] * 25.4 / 72, 4), scalingTenths=40,
            pageLayout=layout.PageLayout(pageWidth=W, pageHeight=H, leftMargin=ml, rightMargin=mr,
                                         topMargin=mt, bottomMargin=mb)))
    else:
        W, H, ml, mr = 1189, 1682, 70, 69  # A4 at music21's default scaling
    if 'composer' in info:
        sc.metadata.composer = info['composer']
    if 'arranger' in info:
        sc.metadata.addContributor(metadata.Contributor(role='arranger', name=info['arranger']))
    if 'lyricist' in info:
        sc.metadata.addContributor(metadata.Contributor(role='lyricist', name=info['lyricist']))
    # visible header (MusicXML <credit>): positions in tenths from the bottom-left page corner
    from music21 import text as m21text

    def shown(key_):
        return ('Arr.: ' if key_ == 'arranger' else '') + info[key_]
    for key_, x, y, just, size in (('title', W / 2, H - 82, 'center', 24), ('subtitle', W / 2, H - 142, 'center', 16),
                                   ('arranger', ml, H - 152, 'left', 11), ('lyricist', ml, H - 182, 'left', 11),
                                   ('composer', W - mr, H - 152, 'right', 11)):
        if key_ in info:
            tb = m21text.TextBox(shown(key_), x, y)
            tb.style.justify = just
            tb.style.alignHorizontal = just
            tb.style.fontSize = size
            tb.page = 1
            sc.insert(0, tb)
    log(f"header: {info}")
    # No automatic re-notation: it would re-split overfull measures (Encore allows them) and re-beam.
    from music21.stream import makeNotation
    for p in sc.parts:
        p.makeAccidentals(inPlace=True, cautionaryNotImmediateRepeat=False)
    for n, orn in getattr(sc, 'pending_ornaments', ()):
        n.expressions.append(orn)
    for p in sc.parts:
        for M in p.getElementsByClass('Measure'):
            # (per voice: music21 doesn't look inside a measure's voices)
            for v in (M.voices or [M]):
                makeNotation.makeTupletBrackets(v, inPlace=True)
    # written to a temporary plain file first: the XML is edited below, and a .mxl is zipped at the end
    with tempfile.TemporaryDirectory() as tmp:
        plain = os.path.join(tmp, 'score.musicxml')
        with indexed_spanners():
            sc.write('musicxml', fp=plain, makeNotation=False)
        with open(plain, encoding='utf-8') as f:
            xml = f.read()
    # tag header credits with their role so MuseScore maps them to title/composer/arranger fields
    for key_ in HEADER_FIELDS:
        if key_ in info:
            i = xml.find('>' + shown(key_).replace('&', '&amp;') + '</credit-words>')
            j = xml.rfind('<credit page="1">', 0, i)
            if i > 0 and j >= 0:
                k = j + len('<credit page="1">')
                xml = xml[:k] + f'\n    <credit-type>{key_}</credit-type>' + xml[k:]
    xml = re.sub(r'<caesura placement="single"\s*/>', '<caesura>single</caesura>', xml)
    # music21 writes spread="0" on a crescendo's start wedge (valid MusicXML), but MuseScore takes it as
    # the hairpin's height and draws a flat line. Without spread, readers use their default opening.
    xml = re.sub(r'(<wedge\b[^>]*?) spread="[^"]*"', r'\1', xml)
    # cue notes (`<type size="cue">`, music21 writes no `<cue/>`): `<cue/>` first, and no `<tie>` (their ties are
    # the `<tied>` notations; MusicXML gives cue notes no `<tie>`)
    def cue(mo):
        body = mo.group(2)
        if '<type size="cue"' not in body or '<grace' in body:
            return mo.group(0)
        body = re.sub(r'\s*<tie type="[^"]*"\s*/>', '', body)
        return mo.group(1) + '\n        <cue />' + body + mo.group(3)
    xml = re.sub(r'(<note\b[^>]*>)(.*?)(</note>)', cue, xml, flags=re.S)
    # voices numbered per staff in a braced part, as notation programs do (1-4 the first staff's, 5-8 the second's):
    # music21 counts on from the first staff's, or uses its numbers again. A lower staff whose voices are then 2 and 3 has
    # its stems the wrong way round in verovio, and MuseScore joins a note printed on the other staff to that staff's
    # voice of the same number. Each voice is written from the measure's start, after a <backup>.
    def staff_voices(mo):
        runs = re.split(r'(<backup>.*?</backup>)', mo.group(0), flags=re.S)
        count, staves_ = {}, []
        for run in runs[::2]:
            staves_.append(None)
            notes = [n_ for n_ in re.findall(r'<note\b.*?</note>', run, flags=re.S) if '<voice>' in n_ and '<staff>' in n_]
            # (the first note that isn't marked as printed on the other staff tells the voice's)
            own = next((n_ for n_ in notes if STAFF_MARK not in n_), None)
            if own:
                s = int(re.search(r'<staff>(\d+)</staff>', own).group(1))
                count[s] = count.get(s, 0) + 1
                staves_[-1] = 4 * (s - 1) + count[s]
        if len(count) < 2 or max(count.values()) > 4:
            return mo.group(0)
        for k, v in enumerate(staves_):
            if v:
                runs[2 * k] = re.sub(r'<voice>\d+</voice>', f'<voice>{v}</voice>', runs[2 * k])
        return ''.join(runs)
    xml = re.sub(r'<measure\b.*?</measure>', staff_voices, xml, flags=re.S)
    # notes printed on the neighbouring staff (beams across the staves of a braced part): that staff's number, for all
    # the notes of a chord
    if STAFF_MARK in xml:
        step = 0

        def other_staff(mo):
            nonlocal step
            head, body = mo.groups()
            mark = re.search(STAFF_MARK + r'(up|down)-\d+', head)
            if '<chord' not in body:
                step = 0
            if mark:
                step = -1 if mark.group(1) == 'up' else 1
                head = re.sub(r'\s+id="[^"]*"', '', head)
            if step:
                body = re.sub(r'<staff>(\d+)</staff>', lambda s: f'<staff>{int(s.group(1)) + step}</staff>', body)
            return head + body
        xml = re.sub(r'(<note\b[^>]*>)(.*?</note>)', other_staff, xml, flags=re.S)
    # an upbeat (measure 0) is not counted in the numbering
    xml = xml.replace('<measure implicit="no" number="0">', '<measure implicit="yes" number="0">')
    # (the second half of a measure split in two by a barline: see to_music21)
    xml = re.sub(r'<measure implicit="no" number="(\d+X)">', r'<measure implicit="yes" number="\1">', xml)
    # music21 writes dashed lines as <bracket>; MuseScore writes a text line ("rit. - - -") as <words>
    # followed by <dashes> in one direction, and reads it back as a line starting after the text
    texts = iter(getattr(sc, 'dash_texts', []))

    def dashes(mo):
        attrs = mo.group(1)
        if 'line-type="dashed"' not in attrs:
            return mo.group(0)
        num = re.search(r'number="(\d+)"', attrs).group(1)
        typ = re.search(r'type="(start|stop|continue)"', attrs).group(1)
        el = f'<dashes type="{typ}" number="{num}" />'
        if typ == 'start':
            t = next(texts, '')
            if t:
                t = t.replace('&', '&amp;').replace('<', '&lt;')
                el = f'<words>{t}</words>\n        </direction-type>\n        <direction-type>\n          ' + el
        return el
    xml = re.sub(r'<bracket\b([^>]*)/>', dashes, xml)
    xml = figured_bass(xml, getattr(sc, 'figured_bass', ()))
    xml = staff_details(xml)
    xml = unpitched(xml)
    xml = tempo_directions(xml)
    xml = open_endings(xml, getattr(sc, 'open_endings', ()))
    xml = barline_fermatas(xml, getattr(sc, 'bar_fermatas', ()))
    xml = xml.replace('<time>\n          <senza-misura />', '<time print-object="no">\n          <senza-misura />')
    # name ungrave in the encoding: a file it wrote may be overwritten by the next conversion
    from . import __version__
    xml = xml.replace('<software>music21', f'<software>ungrave {__version__}</software>\n      <software>music21', 1)
    save_musicxml(dst, xml)


def unpitched(xml):
    """Notes under a percussion clef are unpitched: their <pitch> becomes <unpitched> with the same display
    step and octave (the position on the staff; no alteration). music21 writes every Note with a <pitch>.
    Each position a part uses is an instrument of its own (<score-instrument>, <instrument> in the note; bongos:
    high and low): MuseScore places an unpitched note without one by its default drum set, not where it is
    written, and with one it reads a one-line staff's line as E4 (`percussion1`). Instruments are named after
    the part and the position ("Shaker F4"): MuseScore takes an instrument named like one of its own ("Shaker",
    also "Shaker 1") with that instrument's drum set, whose noteheads and stems override the printed ones. The MIDI
    key is the position's pitch (MusicXML <midi-unpitched> counts from 1)."""
    if '<sign>percussion</sign>' not in xml:
        return xml
    instruments = {}  # part id -> [(step, octave)]

    def part(po):
        perc = False
        pid = re.match(r'<part id="([^"]*)"', po.group(0)).group(1)
        used = instruments.setdefault(pid, [])

        def item(mo):
            nonlocal perc
            if mo.group(0).startswith('<clef'):
                perc = '<sign>percussion</sign>' in mo.group(0)
                return mo.group(0)
            if not perc:
                return mo.group(0)
            n = re.sub(r'<pitch>\s*<step>(\w)</step>\s*(?:<alter>[^<]*</alter>\s*)?<octave>(\d+)</octave>\s*</pitch>',
                       r'<unpitched><display-step>\1</display-step><display-octave>\2</display-octave></unpitched>',
                       mo.group(0))
            pos = re.search(r'<display-step>(\w)</display-step><display-octave>(\d+)</display-octave>', n)
            if pos is None:
                return n  # (a rest)
            pos = (pos.group(1), int(pos.group(2)))
            if pos not in used:
                used.append(pos)
            # (after the duration and ties, as MusicXML orders a note's elements)
            return re.sub(r'(</unpitched>(?:\s*<duration>[^<]*</duration>)?(?:\s*<tie\b[^>]*/>)*)',
                          lambda m: f'{m.group(1)}\n        <instrument id="{pid}-I{used.index(pos) + 1}" />', n,
                          count=1)
        return re.sub(r'<clef\b.*?</clef>|<note\b.*?</note>', item, po.group(0), flags=re.S)
    xml = re.sub(r'<part id=.*?</part>', part, xml, flags=re.S)

    def score_part(mo):
        pid = re.match(r'<score-part id="([^"]*)"', mo.group(0)).group(1)
        used = instruments.get(pid)
        if not used:
            return mo.group(0)
        name = re.search(r'<part-name>([^<]*)</part-name>', mo.group(0))
        name = name.group(1) if name else pid
        sc_, midi = '', ''
        for k, (step, octv) in enumerate(used, 1):
            label = f'{name} {step}{octv}'
            key_ = 12 * (octv + 1) + {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}[step]
            sc_ += (f'\n      <score-instrument id="{pid}-I{k}">\n        <instrument-name>{label}</instrument-name>'
                    f'\n      </score-instrument>')
            midi += (f'\n      <midi-instrument id="{pid}-I{k}">\n        <midi-channel>10</midi-channel>'
                     f'\n        <midi-unpitched>{key_ + 1}</midi-unpitched>\n      </midi-instrument>')
        return mo.group(0).replace('</score-part>', sc_ + midi + '\n    </score-part>')
    return re.sub(r'<score-part id=.*?</score-part>', score_part, xml, flags=re.S)


def open_endings(xml, opened):
    """music21 ends every ending with type="stop" (a hook down at its end): an ending drawn without that
    hook (usually the last one) ends with type="discontinue". `opened`: (measure number, numbers)."""
    if not opened:
        return xml

    def measure(mo):
        num = re.search(r'number="([^"]*)"', mo.group(0)).group(1)
        out = mo.group(0)
        for n, nums in opened:
            if n == num:
                out = out.replace(f'<ending number="{nums}" type="stop"', f'<ending number="{nums}" type="discontinue"')
        return out
    return re.sub(r'<measure\b.*?</measure>', measure, xml, flags=re.S)


def barline_fermatas(xml, fermatas):
    """Write the fermatas over barlines, `fermatas` [(part index, measure number, type)], into the measures'
    right barlines (music21 doesn't write a Barline's `pause`), after the bar-style as MusicXML orders them."""
    if not fermatas:
        return xml
    parts = iter(range(10 ** 6))

    def part(po):
        pi = next(parts)
        want = {n: t for p, n, t in fermatas if p == pi}

        def measure(mo):
            t = want.get(re.search(r'number="([^"]*)"', mo.group(0)).group(1))
            if t is None:
                return mo.group(0)
            return re.sub(r'(<barline location="right">)(\s*)((?:<bar-style>[^<]*</bar-style>)?)',
                          lambda b: f'{b.group(1)}{b.group(2)}{b.group(3)}{b.group(2) if b.group(3) else ""}'
                                    f'<fermata type="{t}" />{"" if b.group(3) else b.group(2)}', mo.group(0), count=1)
        return re.sub(r'<measure\b.*?</measure>', measure, po.group(0), flags=re.S)
    return re.sub(r'<part id=.*?</part>', part, xml, flags=re.S)


def tempo_directions(xml):
    """A metronome mark with a text ("Joyfully" over "q = 100"): music21 writes the text as a direction
    (words with default-y="45", bold) after the metronome's, with no placement: readers print it below the
    staff. It is written first, above the staff, as a system mark (`system="only-top"`: MuseScore makes it
    a system text, shown even when the top part's staff is hidden). (Not in the metronome's direction, as
    MuseScore exports it: MuseScore and verovio then carry the words over to the next metronome mark.)"""
    def fix(mo):
        met, ind, text, staff = mo.group(1), mo.group(2), mo.group(3), mo.group(4) or ''
        return (f'<direction placement="above" system="only-top">{ind}<direction-type>{ind}'
                f'  <words font-weight="bold">{text}'
                f'</words>{ind}</direction-type>{staff}{ind[:-2]}</direction>{ind[:-2]}{met}')
    return re.sub(
        r'(<direction placement="above">(\s*)<direction-type>\s*<metronome\b.*?</direction>)'
        r'\s*<direction>\s*<direction-type>\s*<words default-y="45" font-weight="bold">([^<]*)</words>'
        r'\s*</direction-type>(\s*<staff>\d+</staff>)?\s*</direction>', fix, xml, flags=re.S)


def staff_details(xml):
    """Hidden staves (music21 `StaffLayout(hidden=...)`): music21 writes an empty <staff-layout> in a
    <print> (dropped here, with the <print> if nothing else is in it) and, in a part of several staves
    (braced), <staff-details> without the staff number: it gets the number of the next note's staff."""
    xml = re.sub(r'\n\s*<staff-layout />', '', xml)
    xml = re.sub(r'\n\s*<print>\s*</print>', '', xml)
    xml = re.sub(r'<print( [^>]*)>\s*</print>', r'<print\1 />', xml)  # (a break with it)

    def number(mo):
        rest = xml[mo.end():xml.find('</measure>', mo.end())]
        st = re.search(r'<staff>(\d+)</staff>', rest)
        return f'<staff-details number="{st.group(1)}"{mo.group(1)}' if st else mo.group(0)
    return re.sub(r'<staff-details( print-object="(?:yes|no)" />)', number, xml)


def save_musicxml(dst, xml):
    """Write MusicXML text: compressed when `dst` ends in .mxl, else plain."""
    if str(dst).lower().endswith('.mxl'):
        write_mxl(dst, xml)
    else:
        with open(dst, 'w', encoding='utf-8') as f:
            f.write(xml)


def read_musicxml(path):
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
    xml = re.sub(r'(<print\b[^>]*?) new-(?:system|page)="yes"', r'\1', xml)
    return re.sub(r'\n\s*<print\s*/>|\n\s*<print>\s*</print>', '', xml)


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
