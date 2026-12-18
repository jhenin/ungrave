"""The voices of a measure that doesn't add up, found by a search: every event placed in time, each voice without overlap, at
the least cost in broken engraving conventions."""
import collections
import itertools
from fractions import Fraction as F

from .common import voice_of
from .model import Rest
from .score import other_voice_onset

# costs of breaking a convention, in arbitrary units
STEM = 1.0  # two voices sounding, a stem up in the lower one or down in the upper one
BEAM = 4.0  # two notes of one beam in two voices
MOVE = 0.4  # an event in another voice than its stem or height alone said
GAP = 1.5  # a voice silent without a printed rest, after its first event
ENTER = 0.8  # ...before it
END = 1.0  # ...up to the measure's end
CROSS = 1.0  # the upper voice's notes under the lower one's, at one time
SHIFT = 0.5  # events sounding together, not aligned: per staff space beyond a notehead's shift
THIRD = 1.0  # a third voice
OTHER_STAFF = 2.0  # another time than that of an event of another staff at the same x
LIMIT = 4.2  # the cost over which a solution explains away another misreading: the measure is left as read, with its warning
BEAM_WIDTH = 150  # states kept after each event


def length(e):
    return e[2].dur if e[0] == 'r' else e[2][0].dur


def height(e):
    """(top, bottom) of an event, y down."""
    return (e[2].y, e[2].y) if e[0] == 'r' else (min(h.y for h in e[2]), max(h.y for h in e[2]))


def stem(e):
    s = None if e[0] == 'r' else e[2][0].stem
    return s[2] if s else 0


def beside(a, b, sp):
    """Whether two events, a before b, may start together: notes whose heads overlap or touch, or a rest moved out of the way
    (a long one stands in the middle of its time)."""
    dx = b[1] - a[1]
    if a[0] == b[0] == 'c':
        return dx < 1.3 * max(h.x + h.w for h in a[2]) - 1.3 * a[1]
    rest = a if a[0] == 'r' else b
    return dx < (5 if length(rest) >= 4 else 2.2) * sp if a[0] != b[0] else dx < sp


def solve(events, mlen, sp, known=(), most=2):
    """The least costly placement of the events of a measure lasting `mlen` in up to `most` voices: (cost, [(voice, onset)]
    in the order of `events`, sorted by x), or None. `known`: [(x, onset)] of events of other staves."""
    n = len(events)
    if not n or n > 40:
        return None
    beams = [{id(r) for r in e[2][0].beam_rects} if e[0] == 'c' else set() for e in events]
    start = (0.0, (F(0),) * most, (), F(0))  # cost, end of each voice, placements, time of the last event
    states = [start]
    for i, e in enumerate(events):
        d, x = length(e), e[1]
        at_x = {t for kx, t in known if abs(kx - x) < 0.5 * sp}
        dx = (x - events[i - 1][1]) / sp if i else 0
        near = i and beside(events[i - 1], e, sp)
        nxt = {}
        for cost, ends, placed, last in states:
            times = {t for t in ends if t >= last} | {last} | {t for t in at_x if t > last}
            for t in times:
                if t + d > mlen or (i and t == last and not near) or (not i and t != 0):
                    continue
                if i and t > last and dx < 0.3:
                    continue  # (at one x: at one time)
                for v in range(most):
                    if ends[v] > t or (v and v >= len({p for p, _ in placed}) + 1 and v > 1):
                        continue
                    c = cost
                    if i and t == last:
                        c += SHIFT * max(0, dx - 1.5)
                    if ends[v] < t:
                        c += ENTER if not any(p == v for p, _ in placed) else GAP
                    if v == 2 and not any(p == 2 for p, _ in placed):
                        c += THIRD
                    if v != min(voice_of(e[0], e[2]) - 1, most - 1):
                        c += MOVE
                    if at_x and t not in at_x:
                        c += OTHER_STAFF
                    together = [(j, p) for j, (p, t0) in enumerate(placed) if p != v and t0 + length(events[j]) > t]
                    for j, p in together:
                        hi, lo = (e, events[j]) if v < p else (events[j], e)
                        if height(hi)[0] > height(lo)[0]:
                            c += CROSS
                    if together and v < 2:
                        s = stem(e)
                        if s and (s > 0) != (v == 1):
                            c += STEM
                        for j, p in together:
                            s = stem(events[j])
                            if s and p < 2 and (s > 0) != (p == 1):
                                c += STEM / 2
                    if beams[i]:
                        for j, (p, _) in enumerate(placed):
                            if p != v and beams[j] & beams[i]:
                                c += BEAM
                                break
                    new = tuple(t + d if w == v else q for w, q in enumerate(ends))
                    k = (new, t, tuple(p for p, _ in placed[-3:]) + (v,))
                    if k not in nxt or nxt[k][0] > c:
                        nxt[k] = (c, new, placed + ((v, t),), t)
        states = sorted(nxt.values(), key=lambda s: s[0])[:BEAM_WIDTH]
        if not states:
            return None
    best = None
    for cost, ends, placed, _ in states:
        # (one voice fills the measure with what is printed: a silence put in would hide a note not read)
        sums = collections.defaultdict(F)
        for (v, _), e in zip(placed, events):
            sums[v] += length(e)
        if mlen not in sums.values():
            continue
        c = cost + sum(END for v in {p for p, _ in placed} if ends[v] < mlen)
        if best is None or c < best[0]:
            best = (c, [(v + 1, t) for v, t in placed])
    return best


def unsound(m, mlen):
    """Whether a measure's voices don't add up, as `score.StaffWriter` places them (a voice may enter or pause at another's
    event): one too long, or none reaching the measure's end."""
    by = collections.defaultdict(list)
    for e in m.events:
        by[voice_of(e[0], e[2])].append(e)
    if not by:
        return False
    main = max(by, key=lambda v: (sum(map(length, by[v])), -v))
    main_t, placed, ends = [], [], []
    for v in [main] + [v for v in by if v != main]:
        t = F(0)
        for e in by[v]:
            if v != main:
                t = other_voice_onset(e[1], t, by[v], main_t, placed, m.sp)
            placed.append((e[1], t))
            if v == main:
                main_t.append((e[1], t))
            t += length(e)
        ends.append(t)
    return max(ends) > mlen or mlen not in ends


def onsets(m):
    """[(x, onset)] of a measure whose first voice fills it."""
    t, out = F(0), []
    for e in m.events:
        if voice_of(e[0], e[2]) == 1:
            out.append((e[1], t))
            t += length(e)
    return out if m.meter and t == F(m.meter[0] * 4, m.meter[1]) else []


def take_from_next_staff(parts, braces):
    """Notes of a keyboard part's voice printed on its other staff without a beam to tell it (a melody passing under the
    right hand, its stems up from the left hand's staff): where a staff's only voice is too short, the chords of a voice of
    the staff next to it that isn't full, their stems towards the short one, go to it (`Note.home`) if one choice of them, and
    only one, fills the measure and puts every note at the time of those it stands over, in the next staff's full voice."""
    for pi, pj in ((a, b) for brace in braces for a in brace for b in (a - 1, a + 1) if b in brace):
        for m, n in zip(parts[pi], parts[pj]):
            if not m.meter or not n.meter or m.senza or m.filler or n.filler:
                continue
            mlen = F(m.meter[0] * 4, m.meter[1])
            short = mlen - sum(map(length, m.events))
            if short <= 0 or len({voice_of(e[0], e[2]) for e in m.events}) != 1 \
                    or any(e[0] == 'c' and (e[2][0].home or e[2][0].cross) for e in m.events):
                continue
            by = collections.defaultdict(list)
            for e in n.events:
                by[voice_of(e[0], e[2])].append(e)
            full = next((v for v in sorted(by) if sum(map(length, by[v])) == mlen), None)
            if full is None:
                continue
            at, t = [], F(0)
            for e in by[full]:
                at.append((e[1], t))
                t += length(e)

            def in_time(events):
                t = F(0)
                for e in sorted(events, key=lambda e: e[1]):
                    if any(abs(x - e[1]) < 0.5 * m.sp and t != t0 for x, t0 in at):
                        return False
                    t += length(e)
                return t == mlen
            may = [e for v, es in by.items() if v != full and sum(map(length, es)) < mlen for e in es
                   if e[0] == 'c' and stem(e) == (-1 if pj > pi else 1) and not e[2][0].home and not e[2][0].cross
                   and any(abs(x - e[1]) < 0.5 * m.sp for x, _ in at)
                   and not any(h.tie_start or h.tie_stop or h.slur_start or h.slur_stop for h in e[2])]
            if len(may) > 8:
                continue
            fits = [c for k in range(1, len(may) + 1) for c in itertools.combinations(may, k)
                    if sum(map(length, c)) == short and in_time(m.events + list(c))]
            if len(fits) == 1:
                voice = voice_of(m.events[0][0], m.events[0][2])
                for e in fits[0]:
                    for h in e[2]:
                        h.home, h.voice = pj - pi, voice
                n.events = [e for e in n.events if not any(e is c for c in fits[0])]
                m.events = sorted(m.events + list(fits[0]), key=lambda e: e[1])


def repair(parts):
    """Finds the voices of the measures that don't add up (`solve`), where a measure of another part shows how long they are
    or a voice is too long. Sets them, with hidden rests where a voice is silent; a measure without a good solution stays as
    it is."""
    for mi in range(max((len(ms) for ms in parts), default=0)):
        here = [(pi, ms[mi]) for pi, ms in enumerate(parts) if mi < len(ms) and ms[mi].meter and not ms[mi].filler]
        bad = []
        for pi, m in here:
            if m.senza or len(m.events) < 2 or any(k == 'c' and (o[0].cross or o[0].home) for k, _, o in m.events):
                continue
            if unsound(m, F(m.meter[0] * 4, m.meter[1])):
                bad.append((pi, m))
        for pi, m in bad:
            mlen = F(m.meter[0] * 4, m.meter[1])
            tot = collections.defaultdict(F)
            for e in m.events:
                tot[voice_of(e[0], e[2])] += length(e)
            others = [q for pj, q in here if pj != pi and any(k == 'c' for k, _, _ in q.events)]
            fit = [q for q in others if not unsound(q, F(q.meter[0] * 4, q.meter[1]))]
            if max(tot.values()) < mlen and not fit:
                continue  # (as short as the others, or alone: printed so)
            if max(tot.values()) > mlen and not fit and any(max(tot.values()) == sum(map(length, q.events)) for q in others):
                continue  # (another part is as long, none fits: the meter is not the one read, or a barline is missing)
            widths = sorted(h.w for k, _, o in m.events if k == 'c' for h in o if h.w)
            sp = widths[len(widths) // 2] / 1.25 if widths else 4
            events = sorted(m.events, key=lambda e: e[1])
            known = [p for pj, q in here if pj != pi for p in onsets(q)]
            found = solve(events, mlen, sp, known, 2)
            if found is None or found[0] > LIMIT:
                third = solve(events, mlen, sp, known, 3)
                found = third if third and (found is None or third[0] < found[0]) else found
            if found is None or found[0] > LIMIT:
                continue
            out, ends, before = [], collections.defaultdict(F), {}
            for e, (v, t) in zip(events, found[1]):
                if e[0] == 'r':
                    e[2].voice = v
                else:
                    for h in e[2]:
                        h.voice = v
                if ends[v] < t:
                    x = (before.get(v, m.xa) + e[1]) / 2
                    out.append(('r', x, Rest(t - ends[v], x=x, voice=v, invisible=True)))
                out.append(e)
                ends[v], before[v] = t + length(e), e[1]
            m.events = out
