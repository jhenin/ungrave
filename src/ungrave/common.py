"""Program-independent parts shared by the backends.

A backend reads its PDF into per-system data (a `model.StaffRead` per staff), made of
`Note` chords, rests, barlines, signatures, lyrics and expressions. Everything from there on
(measure assembly, beams, lyric alignment, ties) is common; `score.py` and `musicxml.py` follow.

Tolerances given in points are those of Encore's 16pt staff (4pt staff space); functions that
take a `u` argument scale them by u = staff space / 4.
"""
import collections
import copy
from fractions import Fraction as F

from .jumps import place
from .model import Beam, Glyph, Measure, Note, Rest, replace  # noqa: F401

DIATONIC = 'CDEFGAB'
# bottom staff line of each clef
CLEF_BOTTOM = {'treble': ('E', 4), 'treble8': ('E', 3), 'treble8va': ('E', 5), 'treble15ma': ('E', 6), 'bass': ('G', 2),
               'bass8': ('G', 1), 'alto': ('F', 3), 'tenor': ('D', 3), 'soprano': ('C', 4),
               'mezzo': ('A', 3), 'baritone': ('B', 2),
               # percussion: positions as in the treble clef; a one-line staff (`percussion1`, written with
               # <staff-lines>1) is read as a five-line staff whose middle line is its line, written as the bottom line
               # (E4: MusicXML counts a staff's lines from the bottom; MuseScore reads it so, see `musicxml.PartWriter.instrument`)
               'percussion': ('E', 4), 'percussion1': ('A', 3)}
PERCUSSION = ('percussion', 'percussion1')


BAR_REACH = 3  # staff spaces left of a barline where a dynamic or a text is already the next measure's
# Staff spaces left of a barline where a hairpin's or a dashed line's end is at the barline itself: those ending the measure
# before it stop 0.3 sp or more from it (MuseScore; most 1.1).
LINE_EDGE = 0.2


def note_name(clef, steps):
    """(step, octave) of the note `steps` diatonic steps above the bottom line of `clef`."""
    base = CLEF_BOTTOM[clef]
    idx = DIATONIC.index(base[0]) + base[1] * 7 + steps
    return DIATONIC[idx % 7], idx // 7


def key_alterations(fifths):
    """{step: alteration} of a key signature (beyond 7 sharps or flats: doubled ones)."""
    return {step: (fifths + 6 - i) // 7 for i, step in enumerate('FCGDAEB')}


def page_drawings(page):
    """`page.get_drawings()`, extracted once per page object."""
    if not hasattr(page, '_ungrave_drawings'):
        page._ungrave_drawings = page.get_drawings()
    return page._ungrave_drawings


class UnsupportedPDF(Exception):
    """The PDF can't be converted: no backend recognises it, or its music can't be read."""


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


def tuplet_normal(n):
    """The notes an n-tuplet stands in the time of: the power of two below n (3:2, 5:4, 6:4, 7:4), but a duplet's
    two notes take the time of three (2:3, compound time)."""
    return 3 if n == 2 else 1 << (n.bit_length() - 1)


def apply_tuplet(chs, n):
    """Scale the durations of the chords `chs` for an n-tuplet."""
    normal = tuplet_normal(n)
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
            if sd.filler:
                continue
            st, k = sd.staff, (sd.page, sd.sysno)
            b = systems.get(k)
            systems[k] = (st.x0, st.top - sd.moved, st.x1, st.yb - sd.moved) if b is None else \
                (min(b[0], st.x0), min(b[1], st.top - sd.moved), max(b[2], st.x1), max(b[3], st.yb - sd.moved))
    measures = collections.defaultdict(list)
    for pi, ms in enumerate(parts):
        for mn, m in enumerate(ms, 1):
            if m.box:
                measures[(names[pi], mn)].append((m.page, m.box))
    hides = any(sd.filler for sy in allsys for sd in sy)
    return {'systems': systems, 'measures': dict(measures), 'hides_staves': hides}


def build(systems_all, log, nparts=4):
    """Turn parsed systems into per-part measure lists.

    `systems_all`: [SystemRead]; a staff without a `part` is the part of its position in the system.
    Returns [[Measure]], one list per part."""
    parts = [[] for _ in range(nparts)]
    curkey = [0] * nparts
    times = [None] * nparts  # current time signature of each part
    def last_empty(sd):
        # nothing between the staff's last two barlines
        bars = sd.bars
        if len(bars) < 2:
            return False
        a, b = bars[-2], bars[-1]
        return not any(a - 1 <= x < b - 1 for x in [ch[0].x for ch in sd.chords] + [r.x for r in sd.rests])

    for sysdata in systems_all:
        # an empty space after the last barline is a measure only if another staff has music there (a part
        # resting without a printed rest); empty in every staff it is a cautionary key/time area
        trailing = all(last_empty(sd) for sd in sysdata)
        for pi_, sd in enumerate(sysdata):
            pi = pi_ if sd.part is None else sd.part
            st = sd.staff
            bars = sd.bars
            # measure boundaries: start = after clef/key/time area
            starts = [st.x0] + bars[:-1] if bars else [st.x0]
            ends = bars if bars else [st.x1]
            items = [('c', ch[0].x, ch) for ch in sd.chords] + [('r', r.x, r) for r in sd.rests]
            time = times[pi]
            # a dashed line ending after a barline but before the measure's first note ends the measure
            # before it (MuseScore draws it up to the next note)
            edge = LINE_EDGE * st.sp
            for k, hp in enumerate(sd.hairpins):
                if hp[0] != 'dashes':
                    continue
                mi = next((i for i, (a, b) in enumerate(zip(starts, ends)) if a - edge <= hp[2] < b - edge), None)
                if mi and not any(starts[mi] - edge <= it[1] <= hp[2] for it in items):
                    sd.hairpins[k] = (hp[0], hp[1], ends[mi - 1] - 0.35 * st.sp) + tuple(hp[3:])
            jumps = [(j, *at) for j in sysdata.jumps for at in place(j, starts, ends, st.sp)]
            for mi, (a, b) in enumerate(zip(starts, ends)):
                ts = [t for t in sd.times if a - 2 <= t[0] < b]
                if ts:
                    time = times[pi] = (ts[0][1], ts[0][2]) + tuple(ts[0][3:])
                ev = sorted([it for it in items if a - 1 <= it[1] < b - 1], key=lambda it: it[1])
                if not ev and mi == len(starts) - 1 and mi > 0:
                    if trailing:
                        continue  # empty space after the last barline (e.g. cautionary key/time change)
                    # a measure left blank while other staves play (LilyPond): an invisible measure rest
                    ev = [('r', a + 0.5, Rest(x=a + 0.5, dur=F(0), glyph='blank', invisible=True))]
                reps = sd.repeats
                if not ev and mi == 0 and 'forward' in reps.get(b, ()):
                    # a start-repeat barline after the clef and key: not a measure
                    jumps = [(j, max(i, 1), side) for j, i, side in jumps]
                    continue
                # a volta (ending) bracket over the middle of the measure: (bracket key, numbers, closed, printed here)
                volta = next((((sd.page, sd.sysno, v[0]), v[2], v[3], st in v[4]) for v in sysdata.voltas
                              if v[0] - 2 <= (a + b) / 2 <= v[1] + 2), None)
                dyn = [d for d in sd.dyn if a - BAR_REACH * st.sp <= d[0] < b - BAR_REACH * st.sp]
                words = [w for w in sd.words if (a - BAR_REACH * st.sp <= w[0] < b - BAR_REACH * st.sp) or (mi == 0 and w[0] < a)]
                kc = [k for x, k in sd.keychanges if a - 2 <= x < b - 2]
                if mi == 0:
                    curkey[pi] = st.key
                if kc:
                    curkey[pi] = kc[-1]
                # hairpin end points falling in this measure: (x, hairpin id, 0=start / 1=stop)
                # (one ending on the system's closing barline, continued on the next system, or just past it,
                # within a staff space (MuseScore's "cresc." line): the last measure's)
                last = mi == len(starts) - 1
                hpp = [(x_, id(hp), k_) for hp in sd.hairpins for k_, x_ in enumerate(hp[1:3])
                       if a - edge <= x_ < (b + st.sp if last else b - edge)]
                # (a dashed line continued from the previous system: see `score.Lines`)
                hpc = {id(hp) for hp in sd.hairpins if len(hp) > 5 and hp[5]}
                hpk = {id(hp): (hp[0], hp[3] if len(hp) > 3 else None, hp[4] if len(hp) > 4 else None)
                       for hp in sd.hairpins}
                if sd.time_on_change:
                    prev = next((m.meter for m in reversed(parts[pi])), None)
                    show = time if prev is None or prev != time else None
                else:
                    show = time if ts or not parts[pi] else None
                parts[pi].append(Measure(hp_points=hpp, hp_kind=hpk, hp_cont=hpc, xa=a, xb=b, sp=st.sp, events=ev, time=show, key=curkey[pi],
                                      clef=st.clef_at(a), dyn=dyn, words=words, meter=time, newsys=(mi == 0), apart=sd.apart,
                                      barstyle=sd.barstyles.get(b),
                                      # its closing barline doesn't cross the staff (Mensurstrich)
                                      open_bar=any(abs(b - x_) < 1 for x_ in sd.mensur),
                                      bar_fermata=sd.bar_fermatas.get(b),
                                      repeat_start='forward' in reps.get(a, ()), repeat_end='backward' in reps.get(b, ()),
                                      volta=volta, jumps=[(j, side) for j, i, side in jumps if i == mi],
                                      page=sd.page, where=f"p{sd.page} s{sd.sysno}",
                                      # where the measure is printed (None for a hidden staff's filler)
                                      filler=sd.filler, box=None if sd.filler else (a, st.top - sd.moved, b, st.yb - sd.moved)))
                # a multi-measure rest (`multi` measures under one bar): the measures after its first one, each a
                # measure rest
                multi = next((o.multi for k, _, o in ev if k == 'r' and o.multi), None)
                if multi and len(ev) == 1:
                    m0 = parts[pi][-1]
                    m0.multi = multi
                    for _ in range(multi - 1):
                        r = replace(ev[0][2], multi=None)
                        parts[pi].append(replace(m0, events=[('r', r.x, r)], time=None, newsys=False, dyn=[], words=[],
                                              hp_points=[], barstyle=None, bar_fermata=None, repeat_start=False,
                                              repeat_end=False, jumps=[], multi=None))
                    m_last = parts[pi][-1]
                    m_last.barstyle, m_last.bar_fermata, m_last.repeat_end = m0.barstyle, m0.bar_fermata, m0.repeat_end
                    if multi > 1:
                        m_last.jumps = [j for j in m0.jumps if j[1] == 'end']
                        m0.jumps = [j for j in m0.jumps if j[1] == 'start']
                        m0.barstyle, m0.bar_fermata, m0.repeat_end = None, None, False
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
        return o.dur if k == 'r' else o[0].dur

    def mlen(m):
        return F(m.meter[0] * 4, m.meter[1])

    def voice(m, v):
        return [e for e in m.events if voice_of(e[0], e[2]) == v]

    def splits(m, ev, over):
        # the measure's last event can carry `over` across its closing barline
        if not m.open_bar or not ev:
            return False
        k, _, ch = ev[-1]
        if k == 'r':
            return ch.dur > over and _plain(over) and _plain(ch.dur - over)
        return k == 'c' and not ch[0].tuplet and not ch[0].grace and ch[0].dur > over \
            and _plain(over) and _plain(ch[0].dur - over)

    def fits(ms, j, v, c):
        # measure j, receiving `c` quarters from the one before, adds up (carrying its own surplus on)
        if j >= len(ms) or not ms[j].meter:
            return False
        ev = voice(ms[j], v)
        tot = sum(dur(k, o) for k, _, o in ev) + c
        if tot == mlen(ms[j]):
            return True
        return tot > mlen(ms[j]) and splits(ms[j], ev, tot - mlen(ms[j])) and fits(ms, j + 1, v, tot - mlen(ms[j]))

    for ms in parts:
        for i, m in enumerate(ms[:-1]):
            if not m.open_bar or not m.meter:
                continue
            for v in sorted({voice_of(k, o) for k, _, o in m.events}):
                ev = voice(m, v)
                over = sum(dur(k, o) for k, _, o in ev) - mlen(m)
                if over <= 0 or not splits(m, ev, over) or not fits(ms, i + 1, v, over):
                    continue
                ch = ev[-1][2]
                if ev[-1][0] == 'r':
                    # (a rest printed across the barline: a rest on each side of it)
                    ch.dur -= over
                    nxt = ms[i + 1]
                    nxt.events.insert(0, ('r', nxt.xa + 0.5, replace(ch, dur=over)))
                    continue
                first = ch[0].dur - over
                cont = []
                for h in ch:
                    c = copy.copy(h)
                    c.dur, c.dots = over, 0
                    c.tie_stop, c.tie_start = True, h.tie_start
                    c.slur_start, c.slur_keys_start = 0, []
                    h.slur_stop, h.slur_keys_stop = 0, []
                    c.lyrics, c.artic, c.graces, c.ossias, c.figures = {}, [], [], [], []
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
                nxt.events.insert(0, ('c', nxt.xa + 0.5, cont))


def measured_symbols(parts):
    """A time symbol (C, cut C) whose measures hold twice its usual length in every part, through a run of
    measures under it, means that length (an early-music edition: cut C over a breve per measure, 4/2): the
    measures' meter becomes it, the symbol is kept. Judged on each part's measures with music: most of them
    (60%) hold twice the length, far more (3x) than hold the usual one."""
    def fullest(m):
        tot = collections.defaultdict(F)
        for k, _, o in m.events:
            tot[voice_of(k, o)] += o.dur if k == 'r' else o[0].dur
        return max(tot.values(), default=F(0))
    n = min((len(ms) for ms in parts), default=0)
    mi = 0
    while mi < n:
        met = parts[0][mi].meter
        run = mi
        while run < n and all(ms[run].meter == met for ms in parts):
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
                        ms[k].meter = new + tuple(ms[k].meter[2:])
                        if ms[k].time:
                            ms[k].time = new + tuple(ms[k].time[2:])
        mi = run


def fill_unmetered(parts):
    """Measures without a time signature (unmetered music, e.g. an early-music edition: senza misura) last
    as long as their fullest voice, over all parts (a measure holding only a rest takes the others'
    length): such a measure gets that length as its meter and is marked `senza`. A part whose measure
    is shorter is then reported by the duration check. A measure empty in every part (nothing read)
    takes the previous one's length, else 4 quarters."""
    last = F(4)
    for mi in range(max((len(ms) for ms in parts), default=0)):
        ms_ = [ms[mi] for ms in parts if mi < len(ms) and ms[mi].meter is None]
        if not ms_:
            continue
        best = F(0)
        for m in ms_:
            if len(m.events) == 1 and m.events[0][0] == 'r':
                continue
            tot = collections.defaultdict(F)
            for k, _, o in m.events:
                tot[voice_of(k, o)] += o.dur if k == 'r' else o[0].dur
            best = max([best] + list(tot.values()))
        if not best:  # rests only, or nothing at all
            best = max((m.events[0][2].dur for m in ms_ if m.events), default=last)
        last = best
        for m in ms_:
            m.meter = (int(best * 8), 32)
            m.senza = True


def agreed_length(lengths, mlen):
    """The length of a measure of the meter `mlen` where the parts with notes, lasting `lengths`, show together that it is
    another one (a triple time without a signature, two units between barlines, a short last measure...): that of more than
    half of them, at least two, when none lasts `mlen`. None: no such agreement."""
    best, n = collections.Counter(lengths).most_common(1)[0] if lengths else (None, 0)
    return best if n > 1 and 2 * n > len(lengths) and mlen not in lengths else None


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
            if m.filler or not m.meter:
                continue
            ev = [(x, k, o) for k, x, o in m.events if voice_of(k, o) == 1]
            durs = [o.dur if k == 'r' else o[0].dur for x, k, o in ev]
            if not ev or sum(durs) != F(m.meter[0] * 4, m.meter[1]) \
                    or (len(ev) == 1 and ev[0][1] == 'r'):
                continue
            t = F(0)
            for (x, k, o), d in zip(ev, durs):
                cols.append((x, t, pi))
                t += d
            where = where or m.where
        cols.sort()
        for (x1, t1, p1), (x2, t2, p2) in zip(cols, cols[1:]):
            if x2 - x1 <= tol and p1 != p2 and t1 != t2:
                log(f"{where} {names[p1]}/{names[p2]} m{mi + 1}: notes at x{x1:.0f} start at {t1} and {t2}")
                break


def voice_of(kind, obj):
    """Voice number of an event (a chord, its Notes, or a Rest)."""
    return obj.voice if kind == 'r' else obj[0].voice


def lone_voice_run(ev, mlen, sp):
    """The voice-2 chords of a measure's events `ev` (lasting `mlen` quarters, its staff space `sp`) that are voice 1 (see
    `single_voice_runs`), or []. Changes nothing."""
    if len({voice_of(k, o) for k, _, o in ev}) != 2:
        return []

    def dur(k, o):
        return o.dur if k == 'r' else o[0].dur
    v1 = [e for e in ev if voice_of(e[0], e[2]) == 1]
    v2 = [e for e in ev if voice_of(e[0], e[2]) == 2]
    short = mlen - sum(dur(k, o) for k, _, o in v1)
    together = [x for _, x, _ in v1 if any(abs(x - x2) < 0.75 * sp for _, x2, _ in v2)]
    if short <= 0 or not together:
        return []
    lead = [e for e in v2 if e[1] < min(together) - 0.75 * sp]
    trail = [e for e in v2 if e[1] > max(together) + 0.75 * sp]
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
            for _, _, o in lone_voice_run(m.events, F(m.meter[0] * 4, m.meter[1]), m.sp):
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
        return e[2].dur if e[0] == 'r' else e[2][0].dur

    def put(e, v):
        if e[0] == 'r':
            e[2].voice = v
        else:
            for h in e[2]:
                h.voice = v
    for pi, ms in enumerate(parts):
        for mi, m in enumerate(ms):
            ev = m.events
            if not ev or not m.meter or m.senza or m.filler:
                continue
            mlen = F(m.meter[0] * 4, m.meter[1])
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
            away = [(x, o) for k, x, o in m.events if k == 'c' and o[0].home]
            for home in {o[0].home for _, o in away}:
                other = parts[pi + home][mi] if 0 <= pi + home < len(parts) and mi < len(parts[pi + home]) else None
                if not other or not other.meter:
                    continue
                mlen = F(other.meter[0] * 4, other.meter[1])
                tot = collections.defaultdict(F)
                for e in other.events:
                    tot[voice_of(e[0], e[2])] += dur(e)
                # (each at its onset in its own voice: in a gap only if the staff's voice has come just that far)
                gone, at = [], collections.defaultdict(F)
                for e in m.events:
                    v = voice_of(e[0], e[2])
                    if e[0] == 'c' and e[2][0].home == home:
                        gone.append((e[1], at[v], e[2][0]))
                    at[v] += dur(e)
                if mlen in tot.values():
                    continue
                for v in sorted(tot) or [1]:
                    evs = [(x, d, None) for x, d in ((e[1], dur(e)) for e in other.events if voice_of(e[0], e[2]) == v)]
                    t, fill = F(0), []
                    for x, d, h in sorted(evs + gone, key=lambda e: e[0]):
                        if h is None:
                            t += d
                        elif t == d:
                            fill.append((x, h))
                            t += h.dur
                    if t == mlen:
                        other.events += [('r', x, Rest(x=x, dur=h.dur, voice=v,
                                                          tuplet=h.tuplet, invisible=True)) for x, h in fill]
                        other.events.sort(key=lambda e: e[1])
                        break


def fix_ties(parts):
    # propagate cross-system/same-pitch tie stops: next note (of the same voice) after a tie_start with same steps
    for ms in parts:
        prev = {}
        for m in ms:
            for kind, x, obj in m.events:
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
    for ms in parts:
        tied = {}
        for m in ms:
            keyalt = key_alterations(m.key)
            measure_acc = {}
            for kind, x, obj in m.events:
                if kind != 'c':
                    continue
                for n, h in numbered(obj):
                    step, octv = note_name(h.clef or m.clef, h.steps)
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
    marks = sorted({(i, int(w[1])) for ms in parts for i, m in enumerate(ms, 1) for w in m.words
                    if len(w) > 2 and w[2] == 'rehearsal' and w[1].isdigit()})
    counted = {k for k, (i, n) in enumerate(marks) if n in (i - 1, i)}
    for k in range(1, len(marks)):
        (i0, n0), (i1, n1) = marks[k - 1], marks[k]
        if i1 - i0 == n1 - n0 > 0:
            counted |= {k - 1, k}
    if 2 * len(counted) > len(marks):
        for ms in parts:
            for m in ms:
                m.words = [w for w in m.words
                              if not (len(w) > 2 and w[2] == 'rehearsal' and w[1].isdigit())]


def page_layout(page, sp, extent=None):
    """Page geometry of a PyMuPDF `page` for `musicxml.score_xml`: size, staff space `sp` (all in pt) and
    margins (left, top, right, bottom) from `extent`, the box of what the conversion keeps of the page
    (`layout.kept_extent`: not footers, printer's marks...), else from the extent of everything drawn on the page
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
