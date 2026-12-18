"""What joins the notes of a system: ties and slurs, tuplets; the staff of a dynamic."""
import collections
import itertools
from fractions import Fraction as F

from . import common
from .common import apply_tuplet, tuplet_normal
from .conventions import dynamics_side
from .texts import DYNAMIC_TEXT, first_event

ARC_KEYS = itertools.count(1)
# MusicXML dynamics
VALID_DYNAMICS = {'pppppp', 'ppppp', 'pppp', 'ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff', 'ffff', 'fffff', 'ffffff',
                  'fp', 'fz', 'pf', 'rf', 'rfz', 'sf', 'sfp', 'sfpp', 'sfz', 'sfzp', 'sffz', 'n'}


def apply_tuplet_items(items, n):
    """n-tuplet over (x, 'c'|'r', chord|rest) items."""
    apply_tuplet([it[2] for it in items if it[1] == 'c'], n)
    normal = tuplet_normal(n)
    for it in items:
        if it[1] == 'r':
            it[2].dur *= F(normal, n)
            it[2].tuplet = (n, normal)


def slur_tips(a, h, sp):
    """An arc starting at head h like a MuseScore slur, not a tie: its tip over the head's centre and
    0.85 sp or more from it (a tie's tip is 0.73 sp off, past the centre: 0.55-0.64 of the head width)."""
    return abs((a.xa - h.x) / h.w - 0.5) < 0.03 and abs(a.ya - h.y) >= 0.85 * sp


def match_arcs(arcs, system, sysdata, sp, where, log, slur_tips_=False):
    """Ties connect two consecutive notes of the same pitch; any other arc is a slur. An arc running
    off the end of the system starts a tie/slur continued on the next one; an arc starting before the
    first note ends one from the previous system. `slur_tips_`: an arc whose tips are placed like a slur's
    is a slur even between equal pitches (MuseScore, see `slur_tips`)."""
    links = sysdata.links
    for a in arcs:
        ym = (a.ya + a.yb) / 2
        st = min(system, key=lambda s: s.dist(ym))
        # (an arc off its staff, a tie under a low note on ledger lines, may be nearer the next staff: it is the
        # staff's whose noteheads its tips touch, when that one's are more than the nearest staff's)
        def touched(s):
            hs = [h for d in sysdata if d.staff is s for ch in d.chords for h in ch]
            return sum(any(abs(x - (h.x + h.w / 2)) < 1.5 * sp and abs(y - h.y) < 1.5 * sp for h in hs)
                       for x, y in ((a.xa, a.ya), (a.xb, a.yb)))
        near, best = st, max(system, key=lambda s: (touched(s), s is st))
        st = best
        if not touched(best):
            # (an arc from the previous system ends before the first chord's accidentals, out of their heads' reach:
            # it is another staff's than the nearest when the heads it ends at are clearly that one's, notes on ledger
            # lines)
            def ends_at(s):
                hs = [h for d in sysdata if d.staff is s for ch in d.chords for h in ch]
                x0 = min((h.x for h in hs), default=None)
                if x0 is None or not a.xa < x0 - sp or not -2 * sp < x0 - a.xb < 8 * sp:
                    return 1e9
                return min(abs(h.y - a.yb) for h in hs if h.x < x0 + 1.5 * sp)
            cand = min(system, key=ends_at)
            if ends_at(cand) < 2 * sp and ends_at(near) > ends_at(cand) + sp:
                st = cand
        sd = next(d for d in sysdata if d.staff is st)
        # (grace chords too: an arc may start or end on one; never a tie, see below; and an ossia's)
        chords = sd.chords + [g for ch in sd.chords for g in ch[0].graces + ch[0].ossias]
        if not chords:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} on a staff without notes")
            continue

        def cx(ch):
            # (the middle of all its heads: a chord with a second has a head beside the others)
            return (ch[0].x + max(h.x + h.w for h in ch)) / 2
        def vo(ch):
            return ch[0].voice
        # with several voices, chords at the same x are told apart by height
        wy = 0.3 if len({vo(ch) for ch in chords}) > 1 else 0

        def tie_targets(L_, a):
            """Chords a tie from L_ may end on: the next chord of its voice (near the arc end); with
            several voices also another voice's chord at the very next onset."""
            same_v = [ch for ch in ordered if vo(ch) == vo(L_)]
            i = same_v.index(L_)
            nxt = [same_v[i + 1]] if i + 1 < len(same_v) else []
            if not wy:
                return [ch for ch in nxt if abs(cx(ch) - a.xb) < 3 * sp]
            nxt_own = cx(nxt[0]) if nxt else float('inf')
            nxt_any = min((cx(ch) for ch in ordered if cx(ch) > cx(L_) + 0.5), default=float('inf'))
            return [ch for ch in nxt if abs(cx(ch) - a.xb) < 3 * sp] + [
                ch for ch in ordered if vo(ch) != vo(L_) and cx(L_) + 0.5 < cx(ch) <= min(nxt_own, nxt_any + 0.5 * sp) + 0.5
                and abs(cx(ch) - a.xb) < 3 * sp]
        # chord at each end: nearest by x (tips are near the head or its stem)
        L = min(chords, key=lambda ch: abs(cx(ch) - a.xa) + wy * min(abs(h.y - a.ya) for h in ch))
        R = min(chords, key=lambda ch: abs(cx(ch) - a.xb) + wy * min(abs(h.y - a.yb) for h in ch))
        first_x = min(cx(ch) for ch in chords)
        last_x = max(cx(ch) for ch in chords)
        starts_before = a.xa < first_x - 1.5 * sp
        # (an arc ending clearly past the last note's centre has nothing to end on in this system: MuseScore
        # stops such an arc a little before the closing barline)
        ends_after = a.xb > last_x + 1.0 * sp or a.xb > st.x1 - 0.3 * sp
        if starts_before and ends_after:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} spans the whole system; ignored")
            continue
        if not starts_before and abs(cx(L) - a.xa) > 3 * sp:
            log(f"{where}: unmatched arc start at x{a.xa:.0f}")
            continue
        # (an arc from the previous system ends before the accidentals of the first chord, a wide cluster's a few
        # columns of them)
        if not ends_after and abs(cx(R) - a.xb) > 3 * sp and not (
                starts_before and 0 < cx(R) - a.xb < 8 * sp and cx(R) < first_x + 0.5 * sp):
            log(f"{where}: unmatched arc end at x{a.xb:.0f}")
            continue
        ordered = sorted(chords, key=cx)
        if starts_before:
            # continuation from the previous system: a tie if R is tied from there (fix_ties), else a slur end
            hR = min(R, key=lambda h: abs(h.y - a.yb))
            hR.slur_stop += 1
            hR.pending_cont = hR.pending_cont + 1
            links.add('open', a, hR, abs(hR.y - a.yb) / sp, 'stop')
            continue
        if ends_after:
            hL = min(L, key=lambda h: abs(h.y - a.ya))
            nxt = [ch for ch in ordered if cx(ch) > cx(L) + 0.5 and vo(ch) == vo(L)]
            if not nxt and not (slur_tips_ and slur_tips(a, hL, sp)):
                # last chord: tie or slur into the next system; decided later (see resolve_open_arcs)
                hL.open_arcs = hL.open_arcs + 1
                links.add('open', a, hL, abs(hL.y - a.ya) / sp, 'start')
                continue
            # an arc starting before the last note and running off the system: slur, ended by the
            # continuation arc on the next system (or, without one, on the last chord it reaches: Encore ends a
            # slur a little past its last note; see resolve_open_arcs)
            hL.slur_start += 1
            links.add('slur', a, hL, abs(hL.y - a.ya) / sp, 'start')
            last = max((ch for ch in ordered if vo(ch) == vo(L)), key=cx)
            if cx(last) > cx(L) + 0.5:
                hL.runs_off = hL.runs_off + [min(last, key=lambda h: abs(h.y - a.yb))]
            continue
        if L is R:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} starts and ends on one chord")
            continue
        # tie: a level arc from a notehead to the notehead of the same pitch in the next chord (of its
        # voice), each end at its own notehead (the one of its chord nearest to it); when two voices
        # have a chord where the arc starts, either may hold the tie
        tied = False
        if abs(a.ya - a.yb) < 0.5 * sp:
            dmin = min(abs(cx(ch) - a.xa) for ch in chords)
            # (a tie from a dotted note starts after its dot, where another voice's note may be nearer)
            starts = sorted((ch for ch in chords if abs(cx(ch) - a.xa) <= dmin + 0.5 * sp or any(
                h.dots and 0 < a.xa - (h.x + h.w) < 2.5 * sp and abs(h.y - a.ya) < 0.5 * sp for h in ch)),
                            key=lambda ch: min(abs(h.y - a.ya) for h in ch))
            for L_ in starts:
                for T in tie_targets(L_, a):
                    x = min(L_, key=lambda h: abs(h.y - a.ya))
                    y = min(T, key=lambda h: abs(h.y - a.yb))
                    if x.tie_start:  # (two heads on one staff position, G flat and G natural: a tie each)
                        x = next((h for h in L_ if h.steps == x.steps and not h.tie_start), x)
                        y = next((h for h in T if h.steps == y.steps and not h.tie_stop), y)
                    # (the arc may stand well above or below the heads, e.g. on the stem side: Sibelius)
                    if x.steps == y.steps and not x.tie_start and abs(x.y - a.ya) < 2.5 * sp and not (x.grace or y.grace) \
                            and not (slur_tips_ and slur_tips(a, x, sp)):
                        x.tie_start = True
                        y.tie_stop = True
                        links.add('tie', a, x, abs(x.y - a.ya) / sp, 'start')
                        links.add('tie', a, y, abs(y.y - a.yb) / sp, 'stop')
                        tied = True
                        break
                if tied:
                    break
        if tied:
            continue
        if wy and abs(a.ya - a.yb) < 0.5 * sp and not any(vo(ch) == vo(L) and cx(ch) > cx(L) + 0.5 for ch in chords):
            # a level arc from the last note of its voice, ending near another voice's chord it can't be
            # tied to: it continues into the next system (Sibelius ends such ties well before the end)
            h = min(L, key=lambda h: abs(h.y - a.ya))
            h.open_arcs = h.open_arcs + 1
            links.add('open', a, h, abs(h.y - a.ya) / sp, 'start')
            continue
        hl_, hr_ = min(L, key=lambda h: abs(h.y - a.ya)), min(R, key=lambda h: abs(h.y - a.yb))
        hl_.slur_start += 1
        hr_.slur_stop += 1
        links.add('slur', a, hl_, abs(hl_.y - a.ya) / sp, 'start')
        links.add('slur', a, hr_, abs(hr_.y - a.yb) / sp, 'stop')
        # both ends known: the slur is paired by its arc, not by order (a slur inside another one)
        # (a number of its own in the process: an id() would be reused by a later page's arcs)
        key = next(ARC_KEYS)
        if getattr(a, 'dashed', False):
            key = ('dashed', key)
        hl_.slur_keys_start.append(key)
        hr_.slur_keys_stop.append(key)


def resolve_open_arcs(parts):
    """Arcs crossing a system break: the last notes of system N count their `open_arcs`, and the notes
    of system N+1 reached by a continuation arc count `pending_cont`. An open arc to a note of the same
    pitch on the next chord, which a continuation reaches, is a tie (at most one per note); any other
    is a slur (its stop was already counted on the continuation's note)."""
    for ms in parts:
        byvoice = collections.defaultdict(list)
        for m in ms:
            for kind, x, obj in m.events:
                if kind == 'c':
                    byvoice[common.voice_of(kind, obj)].append(obj)
        # all chords in time order, to find a tie continued in another voice (Finale layers)
        timeline = []
        for mi, m in enumerate(ms):
            for kind, x, obj in m.events:
                if kind == 'c':
                    timeline.append((mi, x, obj))
        for evs in byvoice.values():
            for i, ch in enumerate(evs):
                for h in ch:
                    for _ in range(h.open_arcs):
                        nxt = evs[i + 1] if i + 1 < len(evs) else []
                        same = [y for y in nxt if y.steps == h.steps and y.pending_cont]
                        if not same:
                            # the continuation may be in the other voice: first chord of the next
                            # measure with that pitch and a continuation arc
                            mi = next(k for k, x, o in timeline if o is ch)
                            same = [y for k, x, o in timeline if k == mi + 1 for y in o
                                    if y.steps == h.steps and y.pending_cont][:1]
                        if not same and not h.tie_start and len(ch) > 1 \
                                and sum(q.open_arcs for q in ch) > len(ch):
                            # more arcs than notes: a tie each and a slur, though the next system shows no
                            # continuation of this note's
                            y = next((y for y in nxt if y.steps == h.steps and not y.tie_stop), None)
                            if y:
                                h.tie_start = y.tie_stop = True
                                continue
                        if same and not h.tie_start:
                            h.tie_start = True
                            same[0].tie_stop = True
                            same[0].slur_stop -= 1
                            same[0].pending_cont -= 1
                        else:
                            h.slur_start += 1
        # a slur running off a system whose next system has no continuation arc in this part ends on the last chord
        # it reached in its own system
        def system_of(m):
            return m.where.split(' ')[:2]
        notes_by_sys = collections.defaultdict(list)
        for m in ms:
            notes_by_sys[tuple(system_of(m))] += [h for kind, x, o in m.events if kind == 'c' for h in o]
        order = list(notes_by_sys)
        for k, key in enumerate(order):
            nxt = notes_by_sys[order[k + 1]] if k + 1 < len(order) else []
            if any(y.pending_cont > 0 for y in nxt):
                continue
            for h in notes_by_sys[key]:
                for end in h.runs_off:
                    end.slur_stop += 1


def dynamic_votes(L):
    """On which side of their staff a page's dynamics stand, from the ones whose staff is certain: under
    a system's last staff (that staff takes them below) or over its first staff (above). Engraving puts dynamics
    under an instrument's staff but above a voice's (its lyrics take the space below), so staves with lyrics on
    the page (`L.lyric_staves`) and staves without are counted apart (kind 'lyric' / 'plain'). Editorial dynamics, in
    parentheses, are left out (often placed apart, above the staff), and a dynamic between two systems counts only when
    clearly nearer one of them. Returns {kind: Counter('below'/'above')}."""
    systems, mus, texts, sp, fnt, lyric = L.systems, L.mus, L.P.texts, L.sp, L.fnt, L.lyric_staves
    paren = [g for g in mus if g.c == '(' or g.c == '\ue26a']  # (an opening parenthesis: Maestro, SMuFL)
    ys = [(g.y, g.x) for g in mus if g.c in fnt.DYN
          and not any(abs(q.y - g.y) < 0.5 * sp and 0 <= g.x - q.x < 1.5 * sp for q in paren)] \
        + [(t.y, t.x0) for t in texts if t.kind is None and DYNAMIC_TEXT.match(t.text.strip())
           and not t.text.strip().startswith('(')]
    votes = {'lyric': collections.Counter(), 'plain': collections.Counter()}
    allst = [st for sys_ in systems for st in sys_]
    for y, x in ys:
        for sys_ in systems:
            first, last = sys_[0], sys_[-1]
            if not first.x0 - sp <= x <= first.x1:
                continue
            for st, side, d in ((last, 'below', y - last.yb), (first, 'above', first.top - y)):
                if not 0 < d < 8 * sp:
                    continue
                # (the nearest other staff, e.g. of the next system, must be clearly farther)
                other = min((max(o.top - y, y - o.yb) for o in allst if o is not st and (o.top > y if side == 'below' else o.yb < y)),
                            default=1e9)
                if d < 0.6 * other:
                    votes['lyric' if id(st) in lyric else 'plain'][side] += 1
    return votes


def dyn_staff(L, system, y, conv):
    """The staff a dynamic at height y belongs to: in a gap between two staves, the upper one if its kind
    of staff takes dynamics below it and the lower one's doesn't take them above (and the reverse), as
    measured by `dynamic_votes` on the page, or in the score when the page is undecided; else the nearest, the staff above counting `dyn_above_bias` sp nearer (the
    profile's prior)."""
    up = [s_ for s_ in system if s_.yb < y]
    dn = [s_ for s_ in system if s_.top > y]
    # (a dynamic whose origin is inside a staff is that staff's: Encore's stand on its top line)
    inside = [s_ for s_ in system if s_.top <= y <= s_.yb]
    if inside:
        return inside[0]
    if up and dn:
        upper, lower = max(up, key=lambda s_: s_.yb), min(dn, key=lambda s_: s_.top)
        su, sl = (dynamics_side(L.dynamics, kind) or dynamics_side(conv.dynamics, kind)
                  for kind in ('lyric' if id(s_) in L.lyric_staves else 'plain' for s_ in (upper, lower)))
        if su == 'below' and sl != 'above':
            return upper
        if sl == 'above' and su != 'below':
            return lower
    return min(system, key=lambda s_: s_.dist(y) - (L.fnt.dyn_above_bias * s_.sp if s_.yb < y else 0))


def split_run(r, fnt):
    """A run of dynamic glyphs, as a list of runs each spelling a dynamic: the run itself, or the fewest dynamics side by
    side ("f mf", the mf 0.5 sp after the f); None if there are none."""
    if "".join(fnt.DYN[g.c] for g in r) in VALID_DYNAMICS:
        return [r]
    best = None
    for k in range(1, len(r)):
        if "".join(fnt.DYN[g.c] for g in r[:k]) in VALID_DYNAMICS:
            rest = split_run(r[k:], fnt)
            if rest and (best is None or 1 + len(rest) < len(best)):
                best = [r[:k]] + rest
    return best


def match_number(st, sd, n, nx0, nx1, ny, as_text, hooks, sp, strict=False):
    """Give tuplet number n (x nx0-nx1, height ny) the notes it stands for on staff st: True, or
    'text' (a number set as text that is no tuplet), or False (no notes). `strict`: only by what confirms
    it (a bracket, a beam group of n, a tremolo of n notes)."""
    def free(win):
        # notes and rests not already in a tuplet: a tuplet never applies twice (a number printed
        # under a measured tremolo has no notes of its own, and would take its neighbours')
        return all(not (it[2].tuplet if it[1] == 'r' else it[2][0].tuplet) for it in win)
    gx = (nx0 + nx1) / 2
    items = sorted([(ch[0].x, 'c', ch) for ch in sd.chords] + [(r.x, 'r', r) for r in sd.rests],
                   key=lambda it: it[0])
    # bracket: the two halves on each side of the number give the extent of the tuplet
    left = [h for h in hooks if nx0 - 1.5 * sp < h.x1 <= nx0 + 0.5 and h.y0 - sp < ny < h.y1 + sp]
    right = [h for h in hooks if nx1 - 0.5 <= h.x0 < nx1 + 1.5 * sp and h.y0 - sp < ny < h.y1 + sp]
    def fills(win):
        # n notes, or fewer of them making n equal units, the unit a plain value (a quarter and a half
        # under a 3: three quarters in the time of two)
        if len(win) == n:
            return True
        durs = [it[2].dur if it[1] == 'r' else it[2][0].dur for it in win]
        if not win or len(win) > n or any(d is None for d in durs):
            return False
        unit = F(sum(durs)) / n
        return unit > 0 and unit.numerator & (unit.numerator - 1) == 0 \
            and unit.denominator & (unit.denominator - 1) == 0 and all((F(d) / unit).denominator == 1 for d in durs)
    if left and right:
        bx0, bx1 = max(h.x1 for h in left), min(h.x0 for h in right)
        bx0 = min(h.x0 for h in left if h.x1 == bx0)
        bx1 = max(h.x1 for h in right if h.x0 == bx1)
        # (a note's head centre at or after the bracket's start: MuseScore 3 may start it there)
        win = [it for it in items if bx0 - 0.5 * sp <= it[0] + (it[2][0].w / 2 if it[1] == 'c' else 0)
               and it[0] < bx1 - 0.3 * sp]
        if not fills(win):
            # two voices under one bracket's extent: the bracket is the one of the voice on its
            # side (above the staff: stems up and rests above the middle line)
            above = ny < st.center
            win = [it for it in win if (it[2].y < st.center if it[1] == 'r' else
                                        (it[2][0].stem[2] < 0 if it[2][0].stem
                                         else min(h.y for h in it[2]) < st.center)) == above]
        if fills(win) and free(win):
            apply_tuplet_items(win, n)
            return True
    groups_ = collections.defaultdict(list)
    for ch in sd.chords:
        if ch[0].beam_rects:
            groups_[id(ch[0].beam_rects[0])].append(ch)
    def beam_side(chs):
        # (strict: the number on the beam's side, beyond the stems' tips; a number at the heads may be the
        # staff's on the other side, over a beam group of n at the same x)
        return not strict or all((ny - c[0].stem[1]) * c[0].stem[2] > -1.5 * sp for c in chs)
    hit = [chs for chs in groups_.values() if len(chs) == n and not any(c[0].tuplet for c in chs)
           and min(c[0].stem[0] for c in chs) - sp <= gx <= max(c[0].stem[0] for c in chs) + sp
           and beam_side(chs)]
    if hit:
        apply_tuplet(hit[0], n)
        return True
    # a number at a single chord with tremolo strokes: its notes are the tremolo's (MuseScore writes six
    # 16ths of tremolo in a beat as a dotted quarter in a 6:4 tuplet): n of them (a dotted quarter with
    # two strokes: six 16ths), the number beyond the stem's tip (not at the head: the chord of the staff
    # below a number of the staff above)
    trem = [ch for ch in sd.chords if ch[0].tremolo and not ch[0].tuplet and ch[0].stem
            and abs(ch[0].stem[0] - gx) < sp and ch[0].dur * 2 ** ch[0].tremolo == n
            and (ny - ch[0].stem[1]) * ch[0].stem[2] > -0.5 * sp]
    if len(trem) == 1:
        apply_tuplet([trem[0]], n)
        return True
    if strict:
        return False
    if as_text:
        # a beam broken by the lyrics (vocal beaming): n consecutive notes of one value, two of them or more
        # beamed together, in one measure, the number centred over them (within a space)
        chs = sorted(sd.chords, key=lambda ch: ch[0].x)
        for k in range(len(chs) - n + 1):
            run = chs[k:k + n]
            c = (run[0][0].x + run[-1][0].x + run[-1][0].w) / 2
            if abs(c - gx) < sp and len({ch[0].dur for ch in run}) == 1 and not any(ch[0].tuplet for ch in run) \
                    and not any(run[0][0].x < b < run[-1][0].x for b in sd.bars) \
                    and not any(run[0][0].x < r.x < run[-1][0].x for r in sd.rests) \
                    and max(collections.Counter(id(ch[0].beam_rects[0]) for ch in run
                                                if ch[0].beam_rects).values(), default=0) >= 2:
                apply_tuplet(run, n)
                return True
        return 'text'
    best = None
    for k in range(len(items) - n + 1):
        win = items[k:k + n]
        # (the notes of a tuplet are in one measure, and its number stands over them)
        if not free(win) or any(win[0][0] < b < win[-1][0] for b in sd.bars) \
                or not win[0][0] - sp <= gx <= win[-1][0] + 2 * sp:
            continue
        c = (win[0][0] + win[-1][0]) / 2
        if best is None or abs(c - gx) < abs(best[0] - gx):
            best = (c, win)
    if best is None or abs(best[0] - gx) > 4 * sp:
        return False
    apply_tuplet_items(best[1], n)
    return True


def read_dynamics(L, system, sysdata, where, conv, log):
    """Dynamics set as glyphs, each to its staff."""
    fnt, sp, by_staff = L.fnt, L.sp, L.by_staff
    # dynamics: glyph runs, belonging to the nearest staff
    dg = sorted((g for st in system for g in by_staff[id(st)] if g.c in fnt.DYN or g.c in fnt.DYN_EXTRA),
                key=lambda g: (round(g.y), g.x))
    runs = []
    for g in dg:
        # (the next glyph of a run starts right after the previous one, or inside its box when kerned (MuseScore 2's
        # "fp": the p 0.7 sp into the f's advance): one to its left, met next because heights are rounded, is
        # another dynamic)
        if runs and abs(runs[-1][-1].y - g.y) < 0.5 and runs[-1][-1].x < g.x \
                and g.x - runs[-1][-1].bbox[2] < 0.5 * sp:
            runs[-1].append(g)
        else:
            runs.append([g])
    pieces = []
    for r in runs:
        r = [g for g in r if g.c in fnt.DYN]  # without parentheses and spaces
        if r:
            pieces += split_run(r, fnt) or [r]
    for r in pieces:
        name = "".join(fnt.DYN[g.c] for g in r)
        if name not in VALID_DYNAMICS:
            log(f"{where}: dynamic {name!r} at x{r[0].x:.0f} not recognised; ignored")
            continue
        st = dyn_staff(L, system, r[0].y, conv)
        sd = next(d for d in sysdata if d.staff is st)
        sd.dyn.append((r[0].x, name, 'above' if r[0].y < st.center else 'below'))


def place_hairpins(L, system, sysdata, hairpins):
    """Hairpins, each to its staff."""
    staff_of = L.staff_of
    for xl, xr, y, kind in hairpins:
        if staff_of(y) not in system:
            continue
        st = min(system, key=lambda s: s.dist(y))
        next(d for d in sysdata if d.staff is st).hairpins.append(
            (kind, xl, xr, 'above' if y < st.center else 'below'))


def centred_beam(sd, num, sp):
    """Whether a number stands over the middle of a beam group of that many notes."""
    n, x0, x1 = num[:3]
    groups = collections.defaultdict(list)
    for ch in sd.chords:
        if ch[0].beam_rects:
            groups[id(ch[0].beam_rects[0])].append(ch)
    return any(len(g) == n and abs((min(c[0].x for c in g) + max(c[0].x + c[0].w for c in g)) / 2 - (x0 + x1) / 2) < 1.2 * sp
               for g in groups.values())


def beam_distance(sd, n, gx, ny, sp):
    """How far a number (centre gx, height ny) is from the nearest beam of a group of n notes of the staff spanning it."""
    groups = collections.defaultdict(list)
    for ch in sd.chords:
        if ch[0].beam_rects and ch[0].stem:
            groups[id(ch[0].beam_rects[0])].append(ch)
    return min((abs((g[0][0].beam_rects[0].y0 + g[0][0].beam_rects[0].y1) / 2 - ny) for g in groups.values()
                if len(g) == n and min(c[0].stem[0] for c in g) - sp <= gx <= max(c[0].stem[0] for c in g) + sp),
               default=float('inf'))


def read_tuplets(L, system, sysdata, where, texts, log):
    """Tuplets: each number printed at the staves of a system gets its notes (`match_number`)."""
    P, fnt, sp, staff_of = L.P, L.fnt, L.sp, L.staff_of
    # tuplets: numbers (music-font digit glyphs, or italic text) -> beam group containing them,
    # else the nearest run of n notes/rests
    missed = []
    for si, (st, sd) in enumerate(zip(system, sysdata)):
        tg = sorted((g for g in sd.glyphs if g.c in fnt.TUPLET_DIGITS), key=lambda g: g.x)
        runs_ = []
        for g in tg:
            if runs_ and abs(runs_[-1][-1].y - g.y) < 0.5 and g.x - runs_[-1][-1].bbox[2] < 0.3 * sp:
                runs_[-1].append(g)
            else:
                runs_.append([g])
        # (n, x0, x1, y middle, set as text: a fingering, say, unless a bracket or beam confirms it)
        nums = [(int("".join(str(fnt.TUPLET_DIGITS[g.c]) for g in r)), r[0].bbox[0], r[-1].bbox[2],
                 (r[0].bbox[1] + r[0].bbox[3]) / 2, r[0].font == fnt.TEXT_SYMBOL_FONT) for r in runs_]
        nums += [(int(t.text.strip()), t.x0, t.x1, t.y - 0.35 * t.size, False) for t in texts
                 if t.kind == 'tuplet' and staff_of(t.y) is st]
        for t in texts:
            if t.kind == 'maybe-tuplet' and staff_of(t.y) is st and 3 <= int(t.text.strip()) <= 15:
                num = (int(t.text.strip()), t.x0, t.x1, t.y - 0.35 * t.size, True)
                sj = si - 1 if t.y < st.top else si + 1 if t.y > st.yb else si
                for k in dict.fromkeys((si, sj)):
                    if 0 <= k < len(system) and centred_beam(sysdata[k], num, sp) \
                            and match_number(system[k], sysdata[k], *num, P.hooks, sp, strict=True) is True:
                        break
        for num in nums:
            n, nx0, _, _, as_text = num
            if as_text and n < 3:
                sd.unmatched_numbers.append((nx0, str(n)))
                continue
            # what confirms a number (bracket, beam group, tremolo) on its staff or the neighbour on its side
            # before the nearest notes on its own (a triplet's number under a staff over the next one's chord)
            # (between two staves with a beam group of n under it on each, the nearer beam's first: a number under
            # a voice's beam, nearer the next staff, isn't that staff's)
            ny = num[3]
            sj = si - 1 if ny < st.top else si + 1 if ny > st.yb else None
            order = [si] + ([sj] if sj is not None and 0 <= sj < len(system) else [])
            order.sort(key=lambda k: beam_distance(sysdata[k], n, (nx0 + num[2]) / 2, ny, sp))
            if any(match_number(system[k], sysdata[k], *num, P.hooks, sp, strict=True) is True for k in order):
                continue
            got = match_number(st, sd, *num, P.hooks, sp)
            if got == 'text':
                sd.unmatched_numbers.append((nx0, str(n)))  # text, not a tuplet
            elif not got:
                missed.append((si, num))
    for si, num in missed:
        # a number between two staves stands for the notes of the staff they reach towards it (a low
        # passage of the staff above): with none on its own staff, the neighbour on its side
        n, nx0, nx1, ny, as_text = num
        st = system[si]
        sj = si - 1 if ny < st.top else si + 1 if ny > st.yb else None
        if sj is None or not 0 <= sj < len(system) or match_number(system[sj], sysdata[sj], *num, P.hooks, sp) is not True:
            log(f"{where}: tuplet {n} at x{(nx0 + nx1) / 2:.0f} without notes")


def read_words(L, system, sysdata, texts, dashed, conv):
    """Expressions, rehearsal marks, tempo marks and dashed lines, each to its staff."""
    fnt, sp, staff_of = L.fnt, L.sp, L.staff_of
    # expressions, rehearsal marks, tempo (texts nearest to this system): to the staff below them
    for sd in sysdata:
        sd.words = list(sd.unmatched_numbers)
    # a text line right under another one of its style, starting at its x, continues it (one text of two lines)
    for t in sorted((t for t in texts if t.kind is None and (t.system_staff or staff_of(t.y)) in system), key=lambda t: -t.y):
        up = [u_ for u_ in texts if u_.kind is None and u_ is not t and abs(u_.x0 - t.x0) < 1
              and u_.font == t.font and u_.size == t.size and 0 < t.y - u_.y <= 1.5 * t.size]
        if up:
            u_ = max(up, key=lambda u_: u_.y)
            u_.text = u_.text.rstrip() + '\n' + t.text.strip()
            t.kind = 'used'
    for t in texts:
        if t.kind not in (None, 'tempo') or (t.system_staff or staff_of(t.y)) not in system:
            continue
        if fnt.dyn_above_bias or DYNAMIC_TEXT.match(t.text.strip()):
            # placed like dynamics: a gradual dynamic written as a word, or any text with the program's
            # dynamics placement (Finale: below their staff by default)
            st = dyn_staff(L, system, t.y, conv)
        else:
            below = [s_ for s_ in system if s_.top > t.y - 1.5 * sp]
            st = min(below, key=lambda s_: s_.top) if below else system[-1]
        sd = next(d for d in sysdata if d.staff is st)
        if t.kind == 'tempo':
            x0, label, extra = t.tempo
            sd.words.append((x0, label, 'tempo', extra))
        elif t.boxed:
            # (a number may be a measure number, as Capella boxes them: `common.boxed_numbers`)
            sd.words.append((t.x0, t.text.strip(), 'rehearsal'))
        else:
            # a dashed line right after the text ("rit. - - -") makes it a text line
            ln = [d for d in dashed if abs(d[2] - t.y) < sp and -0.5 < d[0] - t.x1 < 2 * sp]
            if ln:
                d = min(ln, key=lambda d: d[0])
                dashed.remove(d)
                # (at a system's start, a text in parentheses, "(dim.)", continues a line from the previous
                # system: MuseScore repeats its text so)
                txt = t.text.strip()
                cont = txt.startswith('(') and txt.endswith(')') and t.x0 < first_event(sd)
                sd.hairpins.append(('dashes', t.x0, d[1], 'above' if t.y < st.center else 'below',
                                       txt[1:-1].strip() if cont else txt, cont))
            else:
                # (x, text, kind, extra, placement): readers put a text without placement below the staff
                sd.words.append((t.x0, t.text.strip(), None, None,
                                    'above' if t.y < st.center else 'below'))
        t.kind = 'used'
    # dashed lines without text (e.g. continued from the previous system)
    for x0, x1, y in [d for d in dashed if staff_of(d[2]) in system]:
        # (mostly the continuation of a "cresc."/"dim." line: placed like dynamics)
        st = dyn_staff(L, system, y, conv)
        next(d for d in sysdata if d.staff is st).hairpins.append(
            ('dashes', x0, x1, 'above' if y < st.center else 'below', None,
             x0 < first_event(next(d for d in sysdata if d.staff is st))))
