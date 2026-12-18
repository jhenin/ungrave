"""One staff of one system: clef, signatures, barlines, chords, rests (`parse_staff`) and its voices."""
import collections
from fractions import Fraction as F

from . import common
from .common import near, set_beam_types
from .layout import cluster, staff_barlines
from .model import Note, Rest, StaffRead


def ambitus_clef(st, gs, sp, fnt):
    """The opening clef of a staff that starts with a range indication (ambitus: the voice's lowest and highest
    notes, LilyPond) before it: no clef near the staff start, only noteheads and accidentals left of the first clef
    within 8 sp. None otherwise."""
    if any(g.c in fnt.CLEFS and g.x < st.x0 + 3 * sp for g in gs):
        return None
    late = sorted((g for g in gs if g.c in fnt.CLEFS and g.x < st.x0 + 8 * sp), key=lambda g: g.x)[:1]
    if late and all(g.c in fnt.NOTEHEADS or g.c in fnt.ACCID for g in gs if st.x0 - sp < g.x < late[0].x):
        return late[0]
    return None


def read_barlines(st, gs, barls, sp, fnt):
    """The barlines of a staff: their x, their styles {x: style}, the lines of each, and the opening clef of a staff that
    starts with an ambitus (`ambitus_clef`)."""
    # barlines: thick-enough vertical lines covering the whole staff
    bl = staff_barlines(st, barls, sp)
    # (nothing between the staff start and a clef after an ambitus is a barline: the line joining the ambitus's two
    # heads, at the same x on every staff, had been read as a short barline)
    amb = ambitus_clef(st, gs, sp, fnt)
    if amb is not None:
        bl = [v for v in bl if not st.x0 + 0.5 * sp < v[0] < amb.x]
    cl = []
    for v in sorted(bl):
        if cl and abs(v[0] - cl[-1][-1][0]) < 0.3 and abs(v[3] - cl[-1][-1][3]) < 0.05:
            continue  # the same barline drawn twice (Finale: overlapping segments for two staff groups)
        if cl and v[0] - cl[-1][-1][0] < 1.2 * sp:
            cl[-1].append(v)
        else:
            cl.append([v])
    bars, barstyles = [], {}
    thin = min((v[3] for v in bl), default=0)
    for c in cl:
        x = c[-1][0]
        bars.append(x)
        ws = [v[3] > 1.6 * thin for v in c]
        if len(c) >= 2:
            barstyles[x] = {(False, False): 'double', (False, True): 'final', (True, False): 'heavy-light',
                            (True, True): 'heavy-heavy'}[(ws[0], ws[-1])]
        elif ws[0]:
            barstyles[x] = 'heavy'
    if not bars or bars[-1] < st.x1 - sp:
        bars.append(st.x1)
    return bars, barstyles, cl, amb


def repeat_barlines(st, gs, sp, fnt, cl):
    """Repeat barlines: {x: 'backward' and/or 'forward'}, and the ids of their dots."""
    # repeat barlines: two dots in the spaces either side of the middle line, before the barline (end of a
    # repeat) or after it (start). The dots are not augmentation dots.
    repeats, rdots = {}, set()
    for c in cl:
        for side, xs in (('backward', (c[0][0] - 1.5 * sp, c[0][0])), ('forward', (c[-1][0], c[-1][0] + 1.5 * sp))):
            ds = [g for g in gs if (g.c == fnt.DOT or g.c in fnt.REPEAT_DOTS) and xs[0] < g.x < xs[1]
                  and abs(g.y - st.center) < 0.9 * sp]
            pair = [g for g in gs if g.c and g.c in fnt.REPEAT_PAIRS and xs[0] < g.x < xs[1]]
            ds += pair
            if pair or (any(g.y < st.center for g in ds) and any(g.y > st.center for g in ds)):
                repeats.setdefault(c[-1][0], set()).add(side)
                rdots.update(id(g) for g in ds)
    return repeats, rdots


def dotted_barlines(st, gs, sp, fnt, rdots):
    """Dotted barlines; the staff's glyphs without the dots of these and of repeats."""
    # a dotted barline (LilyPond's `\bar ";"`, splitting a long measure of early music): a column of three dots or
    # more at one x inside the staff, a space apart, not each with a notehead just left of it (the dots of a
    # dotted chord are). Not augmentation dots; not a measure's end.
    dotted = []
    heads_ = [g for g in gs if g.c in fnt.NOTEHEADS]
    for g in gs:
        if g.c == fnt.DOT and id(g) not in rdots and st.top - 0.5 * sp < g.y < st.yb + 0.5 * sp:
            col = [h for h in gs if h.c == fnt.DOT and abs(h.x - g.x) < 0.3 and st.top - 0.5 * sp < h.y < st.yb + 0.5 * sp]
            if len(col) >= 3 and max(h.y for h in col) - min(h.y for h in col) > 1.5 * sp and not all(
                    any(0 < d.x - n.x < 3 * sp + (n.bbox[2] - n.bbox[0]) and abs(d.y - n.y) < 0.75 * sp
                        for n in heads_) for d in col):
                rdots.update(id(h) for h in col)
                if not dotted or abs(dotted[-1] - g.x) > 0.3:
                    dotted.append(g.x)
    if rdots:
        gs = [g for g in gs if id(g) not in rdots]
    return gs, dotted


def read_clefs(st, gs, sp, fnt, where, log, amb):
    """Sets the staff's opening clef and clef changes. Returns the glyphs that are music and the clef's right end."""
    # clef
    clefg = [g for g in gs if g.c in fnt.CLEFS and g.x < st.x0 + 3 * sp]
    if not clefg and amb is not None:
        # a range indication (ambitus) before the opening clef: not music, dropped
        gs = [g for g in gs if not st.x0 - sp < g.x < amb.x]
        clefg = [amb]
    def clef_name(g):
        name = fnt.CLEFS[g.c]
        if name == 'c':
            name = fnt.C_CLEF_BY_LINE.get(round((st.yb - g.y) / sp) + 1, 'alto')
        if name == 'percussion' and st.lines == 1:
            name = 'percussion1'  # (written with <staff-lines>1)
        # a separate small '8' under the clef (Sibelius): octave clef
        if name in ('treble', 'bass') and any(c.c in fnt.CLEF8 and abs(c.x - g.x) < 2 * sp and c.y > st.yb
                                               for c in gs):
            name += '8'
        return name
    if clefg:
        g = clefg[0]
        st.clef = clef_name(g)
        cx1 = g.bbox[2]
    elif st.lines == 1:
        st.clef = 'percussion1'  # (a one-line staff is a percussion staff)
        cx1 = st.x0
    else:
        st.clef = 'treble'
        cx1 = st.x0
        log(f"{where}: no clef found at the start of a staff; assuming treble")
    # clef changes: (x, clef) of the clefs after the opening one, each in force for what follows it (a
    # change at a measure's start is drawn before its barline). A clef with no note or rest after it is
    # the courtesy clef at the end of a system: the next system starts with it.
    st.clefchanges = []
    for g in sorted((g for g in gs if g.c in fnt.CLEFS and g not in clefg[:1] and g.x > st.x0 + 3 * sp),
                    key=lambda g: g.x):
        if any((c.c in fnt.NOTEHEADS or c.c in fnt.RESTS) and c.x > g.x for c in gs):
            st.clefchanges.append((g.x, clef_name(g)))
    return gs, cx1


def read_heads(st, gs, sp, hsize, fnt):
    """The staff's noteheads, as `Note`s."""
    # noteheads; small ones (grace or cue notes) are read like the others, then set apart (see below)
    heads = []
    for g in gs:
        if g.c in fnt.NOTEHEADS:
            heads.append(Note(g, fnt.NOTEHEADS[g.c], round((st.yb - g.y) / (sp / 2))))
            heads[-1].grace = bool(hsize and g.size < 0.85 * hsize)
            heads[-1].shape = fnt.HEAD_SHAPES.get(g.c)
    for h in heads:
        h.w = h.g.bbox[2] - h.g.bbox[0]
        h.clef = st.clef_at(h.x)
    return heads


def key_signatures(st, gs, heads, bars, sp, fnt, align_sp, cx1):
    """Sets the staff's key. Returns the accidentals, the key changes and the ids of the signatures' accidentals."""
    # signatures: chains of free accidentals right after the clef, or right after a barline
    accs = sorted((g for g in gs if g.c in fnt.ACCID), key=lambda g: g.x)

    def acc_next_to(g):
        # (>= -0.5: glyph boxes may end exactly where the notehead starts, Opus)
        # (a head beside its stem or column, in a chord with a second: the accidental stands left of the head next to
        # it, a head width further)
        return [h for h in heads if abs(h.y - g.y) < 0.3 * sp and (-0.5 <= h.x - g.bbox[2] < 1.0 * sp or any(
            0.5 * k.w < h.x - k.x <= 1.2 * k.w and -0.5 <= k.x - g.bbox[2] < 1.0 * sp for k in heads))]

    def acc_attached(g):
        """An accidental before a head at its height; or, a chord's accidentals standing in several columns, right
        before (touching) one that is, at the height of a head of that chord (Encore's two naturals of a chord a
        third apart had made a key change to C major)."""
        if acc_next_to(g):
            return True
        return any(a.x > g.x and -0.5 * sp <= a.bbox[0] - g.bbox[2] < 0.5 * sp and any(
            abs(h.y - g.y) < 0.3 * sp and abs(h.x - k.x) <= 1.2 * k.w for k in acc_next_to(a) for h in heads)
            for a in accs if a is not g)

    def chain_from(x):
        ch = []
        for g in accs:
            if g.x < x - 0.1:
                continue
            ref = ch[-1].bbox[2] if ch else x
            # (the first sign within 2 spaces of the clef: those of the system's largest staff, `align_sp`, since
            # signatures are aligned across the system, MuseScore spacing them for its largest staff)
            if g.x - ref < (0.6 * sp if ch else 2.0 * max(sp, align_sp or sp)):
                ch.append(g)
            elif g.x > ref:
                break
        if ch and len(ch) == 1 and acc_attached(ch[0]):
            return []
        while ch and acc_attached(ch[-1]):
            # the last ones belong to the first note (a chord's accidentals may stand in several
            # columns): keep the chain only if regular before them
            ch = ch[:-1]
        if ch and all(not acc_attached(g) for g in ch):
            # a single natural/sharp/flat with a head at the same y further right could still be a key
            return ch
        return []

    def fifths(ch):
        return sum(1 for g in ch if fnt.ACCID[g.c] == 1) - sum(1 for g in ch if fnt.ACCID[g.c] == -1)
    keyset = set()
    kc0 = chain_from(cx1)
    st.key = fifths(kc0)
    keyset.update(id(g) for g in kc0)
    keychanges = []

    def key_order(ch):
        """The sharps/flats of a key signature come in a fixed order (flats B E A D G C F, sharps F C G D A
        E B); free accidentals in another order are the accidentals of a chord."""
        sig = [g for g in ch if fnt.ACCID[g.c] in (1, -1)]
        if not sig or any(fnt.ACCID[g.c] != fnt.ACCID[sig[0].c] for g in sig):
            return not sig
        letters = ''.join(common.note_name(st.clef_at(g.x), round((st.yb - g.y) / (sp / 2)))[0] for g in sig)
        return ('BEADGCF' if fnt.ACCID[sig[0].c] < 0 else 'FCGDAEB').startswith(letters)
    for bx in bars[:-1]:
        ch = chain_from(bx)
        if ch and key_order(ch):
            keychanges.append((bx, fifths(ch)))
            keyset.update(id(g) for g in ch)
    return accs, keychanges, keyset


def time_signatures(st, gs, sp, fnt):
    """Time signatures: [(x, num, den[, symbol[, printed numerator]])]."""
    # time signatures: digits above and below the centre, the pair centred on it (several digits side by side), or
    # symbols. Usually at centre -/+ 1 sp; MuseScore 4 sets Petaluma's at -/+ 2 sp (origins on the outer lines)
    times = []
    # (an additive numerator, 2+3+2+3: digits and '+' glyphs; the measure lasts their sum)
    dy = fnt.TIME_DIGIT_DY * sp
    tops = [g for g in gs if (g.c in fnt.TIME_DIGITS or g.c in fnt.TIME_PLUS) and 0.6 * sp < st.center - (g.y - dy) < 2.3 * sp]
    bots = [g for g in gs if g.c in fnt.TIME_DIGITS and 0.6 * sp < (g.y - dy) - st.center < 2.3 * sp]
    # numerators: glyphs touching each other (a gap under half a space between one box and the next), on one line
    runs_t = []
    for g in sorted(tops, key=lambda g: g.x):
        if runs_t and g.x - runs_t[-1][-1].bbox[2] < 0.5 * sp and abs(g.y - runs_t[-1][-1].y) < 0.3 * sp:
            runs_t[-1].append(g)
        else:
            runs_t.append([g])
    for tg in runs_t:
        c = [tg[0].x, tg[-1].x]
        # (the denominator as far below the centre as the numerator above it)
        bg = sorted((g for g in bots if c[0] - 2 * sp < g.x < c[-1] + 2 * sp
                     and abs((tg[0].y + g.y) / 2 - dy - st.center) < 0.4 * sp), key=lambda g: g.x)
        if bg and any(g.c in fnt.TIME_DIGITS for g in tg):
            beats = "".join('+' if g.c in fnt.TIME_PLUS else str(fnt.TIME_DIGITS[g.c]) for g in tg).strip('+')
            den = int("".join(str(fnt.TIME_DIGITS[g.c]) for g in bg))
            if '+' in beats:
                times.append((min(c[0], bg[0].x), sum(int(b) for b in beats.split('+') if b), den, None, beats))
            else:
                times.append((min(c[0], bg[0].x), int(beats), den))
    for g in gs:
        if g.c in fnt.TIME_SYMBOLS and near(g.y - fnt.TIME_SYMBOL_DY * sp, st.center, 0.5 * sp):
            t = (g.x,) + fnt.TIME_SYMBOLS[g.c]
            # (a symbol drawn over digits: they are covered on the page, Capella's way to print a cut C for 4/2; the symbol is
            # shown, the digits tell its length)
            under = next((d for d in times if len(d) == 3 and abs(d[0] - g.x) < sp), None)
            if under:
                times.remove(under)
                t = (g.x,) + under[1:] + (t[3],)
            times.append(t)
    return times


def lone_time_digits(sd, fnt):
    """[(x, digit)] of the time digits standing alone on a staff's middle line: a "3" for triple time, without a denominator
    (early music). Not read as a signature: how long its measures are is seen on their notes."""
    st = sd.staff
    return [(g.x, fnt.TIME_DIGITS[g.c]) for g in sd.glyphs
            if g.c in fnt.TIME_DIGITS and near(g.y - fnt.TIME_DIGIT_DY * st.sp, st.center, 0.3 * st.sp) and st.x0 < g.x < st.x1
            and not any(abs(g.x - t[0]) < 3 * st.sp for t in sd.times)]


def times_in_mid_measure(sd):
    """The x of the time signatures printed after notes or rests of their measure, where MusicXML has no place for one."""
    events = [c[0].x for c in sd.chords] + [r.x for r in sd.rests]
    return [t[0] for t in sd.times
            if any(max([sd.staff.x0] + [b for b in sd.bars if b < t[0] + 2]) < x < t[0] for x in events)]


def drop_ambitus(st, gs, heads, accs, bars, keyset, times, stems, fnt):
    """The noteheads and accidentals that are music."""
    # a range indication (ambitus) after the clef and key, before the opening time signature (MuseScore): one or two
    # heads without stems, one above the other or touching. Other notes there are music, the signature standing in mid-measure
    t0 = min((t[0] for t in times if not any(st.x0 + 0.5 * st.sp < b < t[0] for b in bars)), default=None)
    before = [h for h in heads if t0 is not None and h.x < t0]
    if 0 < len(before) <= 2 and max(h.x for h in before) - min(h.x for h in before) < 1.5 * before[0].w \
            and not any(g.c in fnt.RESTS and g.x < t0 for g in gs) \
            and not any(min(abs(v[0] - h.x), abs(v[0] - h.x - h.w)) < 0.2 * h.w and v[1] - st.sp < h.y < v[2] + st.sp
                        for v in stems for h in before):
        heads = [h for h in heads if h.x >= t0]
        accs = [g for g in accs if g.x >= t0 or id(g) in keyset]
    return heads, accs


def attach_accidentals(heads, accs, sp, fnt, where, log, keyset, links):
    """Gives each free accidental to its note."""
    # accidentals on notes: nearest free accidental to the left at the same height
    at_head = collections.defaultdict(list)
    for g in accs:
        if id(g) in keyset:
            continue
        cand = [h for h in heads if abs(h.y - g.y) < 0.3 * sp and 0 < h.x - g.x < 5 * sp]
        if cand:
            h = min(cand, key=lambda h: h.x - g.x)
            at_head[id(h)].append(g)
            links.add('accidental', g, h, (h.x - g.x) / sp, 'before')
            if h.acc is None or h.acc_x < g.x:
                h.acc = fnt.ACCID[g.c]
                h.acc_x = g.x
        else:
            # musica ficta: an accidental centred above a note (higher than the chord's top head), for
            # that note only. Its origin over 1 sp above the head's centre (LilyPond: 1.48 sp over a half note with its
            # stem up, 2.5-6.7 sp elsewhere; an accidental of the note itself stands left of it, at its height)
            gx = (g.bbox[0] + g.bbox[2]) / 2
            above = [h for h in heads if h.g.bbox[0] - 0.3 * sp < gx < h.g.bbox[2] + 0.3 * sp and g.y < h.y - sp
                     and not any(abs(o.x - h.x) < 0.5 * sp and g.y < o.y < h.y for o in heads)]
            if above:
                h = min(above, key=lambda h: h.y - g.y)
                h.acc, h.acc_x, h.ficta = fnt.ACCID[g.c], g.x, True
                links.add('accidental', g, h, (h.y - g.y) / sp, 'ficta')
            elif far := [h for h in heads if abs(h.y - g.y) < 0.3 * sp and h.acc is None and 0 < h.x - g.x < 8 * sp
                         and not any(g.x < o.x < h.x - 1.2 * o.w for o in heads)]:
                # (the farthest of a wide chord's columns of accidentals)
                h = min(far, key=lambda h: h.x)
                h.acc, h.acc_x = fnt.ACCID[g.c], g.x
                links.add('accidental', g, h, (h.x - g.x) / sp, 'far')
            else:
                log(f"{where}: accidental at x{g.x:.0f} not attached to a note")
    # two heads side by side on one staff position, with two accidentals before them (a cluster, G flat and G natural):
    # in their order
    for h in heads:
        if len(at_head[id(h)]) == 2:
            twin = [k for k in heads if abs(k.y - h.y) < 0.3 * sp and 0.5 * sp < k.x - h.x < 1.2 * h.w]
            if len(twin) == 1 and twin[0].acc is None:
                for k, g in zip((h, twin[0]), sorted(at_head[id(h)], key=lambda g: g.x)):
                    k.acc, k.acc_x = fnt.ACCID[g.c], g.x
                    links.remove('accidental', g)
                    links.add('accidental', g, k, (k.x - g.x) / sp, 'twin')


def head_stems(heads, stems, sp, links):
    """The stem of each notehead that has one: {id(head): (stem, direction)}."""
    # chords: heads sharing a stem; stemless heads (whole notes) by x
    hstem = {}
    taken = {}
    for h in heads:
        if h.kind in ('whole', 'breve'):
            continue  # (never a stem: the one at its side is another voice's, a quarter overlapping it)
        cands, u = [], sp / 4  # (costs: the distances in quarters of a staff space)

        def right_edge(x, h=h):
            return h.x + 0.6 * h.w <= x <= h.x + h.w + 0.15 * sp
        for v in stems:
            x, y0, y1, w = v
            # (an x head's stem starts at its corner, not at its middle)
            pad = 0.8 * sp if h.shape else 0.6 * sp
            if y0 - pad <= h.y <= y1 + pad:
                # (the right edge: glyph boxes may include side bearing (Opus), so the stem may be up to
                # 40% of the width inside it)
                if right_edge(x) and y0 < h.y - sp:                    # stem up, on the right of the head
                    cands.append((min(abs(x - (h.x + h.w)) / u, 0.59), v, -1, 'up'))
                elif abs(x - h.x) < 0.15 * sp and y1 > h.y + sp:            # stem down, on the left
                    cands.append((abs(x - h.x) / u, v, 1, 'down'))
                elif abs(x - h.x) < 0.15 * sp and y0 < h.y - sp:            # head on the right of an up stem (second)
                    cands.append((0.5 + abs(x - h.x) / u, v, -1, 'second, up'))
                elif right_edge(x) and y1 > h.y + sp:                  # head on the left of a down stem (second)
                    cands.append((0.5 + min(abs(x - (h.x + h.w)) / u, 0.59), v, 1, 'second, down'))
                elif h.shape and abs(x - (h.x + h.w / 2)) < 0.15 * h.w and max(h.y - y0, y1 - h.y) > 2 * sp \
                        and min(abs(h.y - y0), abs(h.y - y1)) < sp:     # at the middle of a triangle (Maestro)
                    cands.append((0.5, v, -1 if h.y - y0 > y1 - h.y else 1, 'middle'))
        # a head between the stem of its own column, going up at its right edge, and one going down there, of the next
        # chord a step away (two voices set tight): its column's
        own = [c for c in cands if c[2] < 0 and right_edge(c[1][0])
               and any(k is not h and abs(k.x - h.x) < 0.3 and abs(k.y - c[1][2]) < 0.6 * sp for k in heads)]
        if own:
            cands = [c for c in cands if c in own or not (c[2] > 0 and right_edge(c[1][0]))]
        # prefer a stem that ends at this head over one that only passes through it (crossed voices)
        # ... and a stem whose tip is well beyond this head (a stem reaches ~3 sp past its last head)
        cands = [(c + (0.3 if abs(h.y - (v_[2] if d_ < 0 else v_[1])) > 0.6 * sp else 0)
                  + (0.3 if abs(h.y - (v_[1] if d_ < 0 else v_[2])) < 2 * sp else 0), v_, d_, rule) for c, v_, d_, rule in cands]
        # a notehead printed twice at one place (Finale: a note shared by two voices) has one stem per copy
        pos = (round(h.x), round(h.y))
        cands = [c for c in cands if id(c[1]) not in taken.get(pos, set())] or cands
        if cands:
            _, v, d, rule = min(cands, key=lambda c: c[0])
            hstem[id(h)] = (v, d)
            links.add('stem', h, v, min(abs(v[0] - h.x), abs(v[0] - (h.x + h.w))) / sp, rule)
            taken.setdefault(pos, set()).add(id(v))
    return hstem


def make_chords(heads, sp, hstem, links):
    """The chords: heads sharing a stem, stemless heads side by side."""
    chords = []
    bystem = collections.defaultdict(list)
    loose = []
    for h in heads:
        if id(h) in hstem:
            bystem[hstem[id(h)][0]].append(h)
        else:
            loose.append(h)
    for v, hs in bystem.items():
        hs.sort(key=lambda h: (h.x, h.y))
        x, y0, y1, w = v
        # direction from where the heads are: at the top end of the stem = stem down
        dtop, dbot = min(abs(h.y - y0) for h in hs), min(abs(h.y - y1) for h in hs)
        d = hstem[id(hs[0])][1] if abs(dtop - dbot) < 0.5 * sp else (1 if dtop < dbot else -1)
        stem = (x, y0 if d < 0 else y1, d)
        for h in hs:
            h.stem = stem
        chords.append(hs)
    # a head that needs a stem and has none, touching a head of a stemmed chord of its value a step away: a third
    # column of that chord (a cluster)
    for h in list(loose):
        if h.kind in ('half', 'black'):
            ch = next((ch for ch in chords if any(k.kind == h.kind and k.grace == h.grace and abs(k.steps - h.steps) == 1
                                                  and 0 < abs(k.x - h.x) <= 1.2 * k.w for k in ch)), None)
            if ch:
                h.stem = ch[0].stem
                links.add('stem', h, links.ends(ch[0], 'stem')[0], rule='third column')
                ch.append(h)
                loose.remove(h)
    bare = []
    for c in cluster([h.x for h in loose], 0.5 * sp):
        ch = sorted((h for h in loose if c[0] <= h.x <= c[-1]), key=lambda h: h.y)
        # a stemless chord with a second is printed with one of the two heads beside the other (a head width to
        # its left or right): same value, the heads touching side by side and a step apart; consecutive notes
        # stand further apart
        if bare and ch[0].dur == bare[-1][0].dur and ch[0].x - bare[-1][0].x <= 1.2 * bare[-1][0].w \
                and any(abs(h.steps - k.steps) == 1 for h in ch for k in bare[-1]):
            bare[-1] = sorted(bare[-1] + ch, key=lambda h: h.y)
        else:
            bare.append(ch)
    # three columns of stemless heads side by side, the first two on one staff position: a cluster (G flat, G natural
    # and F), one chord; two columns are two voices in unison (see layer_voices)
    for a_, b_ in list(zip(bare, bare[1:])):
        if a_[0].dur == b_[0].dur and len(cluster([h.x for h in b_], 0.5 * sp)) > 1 and any(
                h.steps == k.steps and 0 < k.x - h.x < h.w for h in a_ for k in b_):
            b_[:] = sorted(a_ + b_, key=lambda h: h.y)
            bare = [c for c in bare if c is not a_]
    chords += bare
    chords.sort(key=lambda ch: min(h.x for h in ch))
    # put the leftmost head first (it is the chord position)
    chords = [sorted(ch, key=lambda h: (h.x, h.y)) for ch in chords]
    for ch in chords:
        for h in ch:
            links.add('chord', h, ch)
    return chords


def dot_owners(gs, heads, sp, hsize, fnt, links):
    """The notehead of each augmentation dot: {id(dot): id(head)}."""
    # augmentation dots: each belongs to the nearest note or rest on its left (the rests below take the dots
    # right after them; a note doesn't take a dot that follows a rest nearer to it)
    rest_dot = {}  # dot id -> x of the rest it follows
    for r in gs:
        if r.c in fnt.RESTS and not (hsize and r.size < 0.85 * hsize):
            for d in gs:
                if d.c == fnt.DOT and 0 < d.x - r.bbox[2] < 2 * sp and abs(d.y - r.y) < 1.5 * sp:
                    rest_dot[id(d)] = max(rest_dot.get(id(d), r.x), r.x)
    dot_owner, dot_col = {}, {}
    for g in gs:
        gcx = (g.bbox[0] + g.bbox[2]) / 2
        beside = any(0 <= g.x - (h.x + h.w) < 1.0 * sp and -0.8 * sp <= g.y - h.y <= 0.6 * sp for h in heads)
        if g.c == fnt.DOT and not beside and any(
                abs(gcx - (h.x + h.w / 2)) < 0.35 * h.w and 0.8 * sp < abs(g.y - h.y) < 3 * sp for h in heads):
            continue  # under or over a notehead (and not right after one at its height): a staccato
        if g.c == fnt.DOT:
            cand = [h for h in heads if 0 < g.x - (h.x + h.w) < 2.5 * sp and -0.8 * sp <= g.y - h.y <= 0.7 * sp
                    and not rest_dot.get(id(g), -1e9) > h.x]
            if cand:
                # the nearest column on the left, heads at the dot's height first (another voice's head
                # may stand in between); in it, the nearest head, the one under the dot on a tie (a line
                # note's dot is in the space above)
                col = max(cand, key=lambda h: (abs(g.y - h.y) <= 0.6 * sp, h.x)).x
                dot_owner[id(g)] = id(min((h for h in cand if abs(h.x - col) < 0.5),
                                          key=lambda h: (round(abs(g.y - h.y) / (0.25 * sp)), g.y > h.y)))
                dot_col[id(g)] = col
    # a column with as many rows of dots as noteheads: pair them top to bottom (dots below line notes,
    # second voice, would otherwise all go to the lowest head)
    for col in set(dot_col.values()):
        ds = [g for g in gs if dot_col.get(id(g)) == col]
        rows = cluster([g.y for g in ds], 0.3 * sp)
        hs = sorted((h for h in heads if abs(h.x - col) < 0.5), key=lambda h: h.y)
        if len(rows) == len(hs) > 1:
            for row, h in zip(rows, hs):
                for g in ds:
                    if row[0] <= g.y <= row[-1]:
                        dot_owner[id(g)] = id(h)
    by_id = {id(h): h for h in heads}
    # (dots one above the other are of two notes: the second one of a head goes to its nearest neighbour without any)
    for h in heads:
        mine = sorted((g for g in gs if dot_owner.get(id(g)) == id(h)), key=lambda g: abs(g.y - h.y))
        for g in mine[1:]:
            if any(abs(g.x - o.x) < 0.3 * sp and abs(g.y - o.y) > 0.5 * sp for o in mine):
                free = [k for k in heads if abs(k.x - h.x) < 1.2 * h.w and id(k) not in dot_owner.values()
                        and abs(g.y - k.y) < 1.2 * sp and k.kind == h.kind]
                if free:
                    dot_owner[id(g)] = id(min(free, key=lambda k: abs(g.y - k.y)))
    for g in gs:
        h = by_id.get(dot_owner.get(id(g)))
        if h:
            links.add('dot', g, h, (g.x - (h.x + h.w)) / sp)
    return dot_owner


def split_by_dots(chords, gs, sp, fnt, dot_owner, links):
    """The chords, those of two voices taken apart: whole notes over each other, some with a dot and the others above or below
    them without (a chord's notes all have one, but for two a step apart, which may share it)."""
    dotted = {i for g in gs if g.c == fnt.DOT for i in [dot_owner.get(id(g))] if i}
    out = []
    for ch in chords:
        one, two = [h for h in ch if id(h) in dotted], [h for h in ch if id(h) not in dotted]
        if one and two and all(h.kind == 'whole' for h in ch) and (
                max(h.y for h in one) < min(h.y for h in two) - 0.8 * sp or max(h.y for h in two) < min(h.y for h in one) - 0.8 * sp):
            for part in (one, two):
                for h in part:
                    links.remove('chord', h)
                    links.add('chord', h, part)
            out += [one, two]
        else:
            out.append(ch)
    return out


def once(chords):
    """The chords without those drawn a second time at one place with the same stem."""
    out = []
    for ch in chords:
        h = ch[0]
        if not (h.stem and any(o[0].stem and abs(o[0].x - h.x) < 0.3 and abs(o[0].stem[0] - h.stem[0]) < 0.3
                               and o[0].stem[2] == h.stem[2] and o[0].kind == h.kind
                               and sorted(k.steps for k in o) == sorted(k.steps for k in ch) for o in out)):
            out.append(ch)
    return out


def read_rhythm(gs, chords, beams, sp, fnt, dot_owner, links):
    """Beams, flags, dots and tremolo strokes of each chord, and so its duration."""
    # rhythm
    for ch in chords:
        h0 = ch[0]
        stem = next(iter(links.ends(h0, 'stem')), None)
        nbeam = nflag = 0
        ch_beams = []
        strokes = 0
        if h0.stem:
            sx, ye, d = h0.stem
            hy = max(h.y for h in ch) if d < 0 else min(h.y for h in ch)
            ylo, yhi = min(hy, ye) - 0.5 * sp, max(hy, ye) + 0.5 * sp
            strokes = 0
            for r in beams:
                if r.x1 - r.x0 < 2 * sp and abs((r.x0 + r.x1) / 2 - sx) < 0.2 * (r.x1 - r.x0) \
                        and min(hy, ye) < r.ymid_at(sx) < max(hy, ye):
                    strokes += 1  # a tremolo stroke: short, across the stem (a beam starts at its stem)
                    links.add('tremolo', r, h0)
                    continue
                if r.x0 - 0.5 <= sx <= r.x1 + 0.5 and r.thickness_at(min(max(sx, r.x0), r.x1)) < 3 * sp:
                    ym = r.ymid_at(min(max(sx, r.x0), r.x1))
                    if ylo <= ym <= yhi and abs(ym - ye) < 3.5 * sp:
                        ch_beams.append(r)
            ch_beams.sort(key=lambda r: -d * r.ymid_at(min(max(sx, r.x0), r.x1)))
            # beams start at the stem's tip and stack toward the head: one crossing the stem further
            # in belongs to another stem at the same x (two voices)
            kept, prev = [], ye
            for r in ch_beams:
                ym = r.ymid_at(min(max(sx, r.x0), r.x1))
                if abs(ym - prev) > 1.5 * sp:
                    break
                kept.append(r)
                links.add('beam', r, stem, abs(ym - prev) / sp, 'next level' if len(kept) > 1 else 'at the tip')
                prev = ym
            ch_beams = kept
            nbeam = len(ch_beams)
            # a flag on the stem: its origin at the tip, or along the stem above the head's own space
            # (NoteWorthy's stem-up flags have their origin 2 sp below the tip)
            # Flags stacked on one stem add up: Finale draws a 16th as the 8th flag and an extension flag, a
            # 32nd with two extensions (each piece is `flag` 1 in its tables).
            toward = 1 if hy > ye else -1
            on_stem = [g for g in gs if g.c in fnt.FLAGS and ((abs(g.x - sx) < 0.3 * sp and (
                abs(g.y - ye) < 1.5 * sp or 0 < (g.y - ye) * toward < abs(hy - ye) - 0.75 * sp))
                or (fnt.FLAG_AT_HEAD and any(abs(g.x - h.x) < 0.3 * sp and abs(g.y - h.y) < 0.3 * sp for h in ch)))]
            for g in on_stem:
                links.add('flag', g, stem, abs(g.y - ye) / sp)
            flags = {(g.c, round(g.y, 1)): fnt.FLAGS[g.c] for g in on_stem}
            nflag = sum(flags.values())
            nbeam = max(nbeam, nflag)
        # tremolo glyphs (`TREMOLOS`: strokes drawn as one glyph, Maestro's '@'): across the stem between head and
        # tip, or, without a stem, over or under the head (a whole note's)
        x_at = h0.stem[0] if h0.stem else h0.x + (h0.g.bbox[2] - h0.g.bbox[0]) / 2
        ys = [h.y for h in ch] + ([h0.stem[1]] if h0.stem else [])
        y0, y1 = (min(ys), max(ys)) if h0.stem else (min(ys) - 3 * sp, max(ys) + 3 * sp)
        for g in gs:
            if g.c in fnt.TREMOLOS and g.bbox[0] - 0.5 <= x_at <= g.bbox[2] + 0.5 and y0 - 0.5 * sp <= g.y <= y1 + 0.5 * sp:
                strokes += fnt.TREMOLOS[g.c]
                links.add('tremolo', g, h0)
        for h in ch:
            h.dots = sum(1 for g in gs if g.c == fnt.DOT and dot_owner.get(id(g)) == id(h))
        dots = max(h.dots for h in ch)
        dur = common.BASE_DUR[h0.kind] / (2 ** nbeam) * (2 - F(1, 2 ** dots))
        for h in ch:
            h.beams, h.dur, h.chord = nbeam, dur, ch
            h.tremolo = strokes
            h.beam_rects = h.all_beams = ch_beams
            h.beam_types = []
            h.flag_beams = nflag  # (counted beside beams too: they may be another staff's, `drop_lone_beams`)


def drop_lone_beams(chords, sp, links):
    """Takes from a chord the beams of another staff."""
    # a long beam reaching a single chord of this staff belongs to another staff (a stem of this staff
    # ending on a beam of the next one, Capella)
    usage = collections.Counter(id(r) for ch in chords for r in ch[0].beam_rects)
    for ch in chords:
        lone = [r for r in ch[0].beam_rects if usage[id(r)] == 1 and r.x1 - r.x0 > 2.5 * sp]
        if lone:
            for r in lone:
                links.remove('beam', r, links.ends(ch[0], 'stem')[0])
            rects = [r for r in ch[0].beam_rects if r not in lone]
            nbeam = max(len(rects), ch[0].flag_beams)
            dots = max(h.dots for h in ch)
            dur = common.BASE_DUR[ch[0].kind] / (2 ** nbeam) * (2 - F(1, 2 ** dots))
            for h in ch:
                h.beams, h.dur, h.beam_rects = nbeam, dur, rects


def two_note_tremolos(chords, beams, sp, links):
    """Two-note tremolos (`Note.tremolo2`)."""
    # a two-note (fingered) tremolo: strokes between the stems of two consecutive chords, touching neither; each
    # note lasts half its printed value (MuseScore writes a 2:1 time modification)
    used = {id(r) for ch in chords for r in ch[0].beam_rects}
    order = sorted(chords, key=lambda ch: ch[0].x)
    for c1, c2 in zip(order, order[1:]):
        a, b = c1[0], c2[0]
        if not (a.stem and b.stem) or a.beam_rects or b.beam_rects or a.tuplet or b.tuplet or a.tremolo or b.tremolo:
            continue
        s1, s2 = a.stem[0], b.stem[0]
        ys = sorted([a.stem[1], b.stem[1]] + [h.y for h in c1 + c2])
        strokes = [r for r in beams if id(r) not in used and s1 + 0.2 * sp < r.x0 and r.x1 < s2 - 0.2 * sp
                   and r.x0 - s1 < 2 * sp and s2 - r.x1 < 2 * sp and r.x1 - r.x0 > sp
                   and ys[0] <= (r.y0 + r.y1) / 2 <= ys[-1]]
        if strokes:
            for ch in (c1, c2):
                for h in ch:
                    h.dur, h.tuplet = h.dur / 2, (2, 1)
            for r in strokes:
                links.add('tremolo', r, a, rule='two notes')
                links.add('tremolo', r, b, rule='two notes')
            a.tremolo2, b.tremolo2 = ('start', len(strokes)), ('stop', len(strokes))


def small_chords(chords, bars, sp, where, log, links):
    """The chords of the measures' time: grace notes go with the chord after them, an ossia's with the chord they may
    replace, cue notes are marked."""
    # cue notes: small chords in a measure without any normal-size chord (an instrumental part's cue of another
    # part over its rests): read as notes of their measure (`Note.cue`), in its time
    def measure_of(x):
        return sum(1 for b in bars if b < x - 1)
    normal = {measure_of(ch[0].x) for ch in chords if not ch[0].grace}
    for ch in chords:
        if ch[0].grace and measure_of(ch[0].x) not in normal:
            for h in ch:
                h.grace, h.cue = False, True
    # an ossia: small chords sounding with a normal-size one, their heads over or under its own, a little to its side
    # (sharing 0.4 of the small head's width; a grace note stands clear of its note, by 0.2 sp at least, but may touch the
    # one before, by 0.05 of its width): they go with it (`Note.ossias`)
    for ch in [ch for ch in chords if ch[0].grace and (ch[0].stem or ch[0].kind == 'whole')]:
        x0, x1 = min(h.x for h in ch), max(h.x + h.w for h in ch)
        main = [(min(x1, max(h.x + h.w for h in c)) - max(x0, min(h.x for h in c)), c)
                for c in chords if not c[0].grace and not c[0].cue]
        shared, c = max(main, key=lambda m: m[0], default=(0, None))
        if shared > 0.2 * (x1 - x0):
            for h in ch:
                h.grace, h.cue, h.ossia = False, True, True
            c[0].ossias.append(ch)
            links.add('ossia', ch[0], c[0], (c[0].x - ch[0].x) / sp)
    chords = [ch for ch in chords if not ch[0].ossia]
    # grace notes: small chords with a stem, just before a normal-size chord of the same measure (within
    # 6 sp): they go with it (`Note.graces`), outside the measure's time. Other small notes (the voices' ranges of
    # an early-music edition, stemless) are not read.
    graces = [ch for ch in chords if ch[0].grace]
    chords = [ch for ch in chords if not ch[0].grace]
    for ch in graces:
        x = ch[0].x
        nxt = min((c for c in chords if c[0].x > x), key=lambda c: c[0].x, default=None)
        if ch[0].stem and nxt and nxt[0].x - x < 6 * sp and not any(x < b < nxt[0].x for b in bars):
            nxt[0].graces.append(ch)
            links.add('grace', ch[0], nxt[0], (nxt[0].x - x) / sp)
        else:
            for h in ch:
                log(f"{where}: small notehead (grace/cue note) at x{h.x:.0f} ignored")
    return chords


def off_centre(ch, x):
    """How far x is from the middle of a chord's heads: of either column, when a second puts some beside the others."""
    return min(abs(h.x + h.w / 2 - x) for h in ch)


def attach_articulations(gs, chords, sp, fnt, dot_owner, links):
    """Gives each articulation to its chord. Returns the fermatas with no chord under them, [(x, name, glyph)]."""
    # articulations: glyph horizontally aligned with a chord; breath marks after the preceding chord
    rest_fermatas = []
    for g in gs:
        if g.c not in fnt.ARTIC or id(g) in dot_owner or g.c in fnt.NOTEHEADS:
            continue  # (an augmentation dot is not a staccato; a notehead is not an articulation: capella3Regular's
            # "U" is a breve, its family's capella "U" a fermata)
        a = fnt.ARTIC[g.c]
        gx = (g.bbox[0] + g.bbox[2]) / 2
        if a in ('breath', 'caesura', 'caesura-single'):
            prev = [ch for ch in chords if ch[0].x < g.x]
            if prev:
                prev[-1][0].artic.append(a)
                links.add('articulation', g, prev[-1][0], (g.x - prev[-1][0].x) / sp, 'after')
            continue
        if a == 'arpeggio':
            # (a column of wiggle segments, rotated: only their origins count) the chord just right of it, its
            # heads within the column's height
            nxt = [ch for ch in chords if 0 < ch[0].x - g.x < 2.5 * sp
                   and min(h.y for h in ch) - 1.5 * sp < g.y < max(h.y for h in ch) + 1.5 * sp]
            if nxt:
                ch = min(nxt, key=lambda ch: ch[0].x)
                links.add('articulation', g, ch[0], (ch[0].x - g.x) / sp, 'before')
                if 'arpeggio' not in ch[0].artic:
                    ch[0].artic.append('arpeggio')
            continue
        if a == 'falloff':
            # a wavy line (segments) starting right after a chord: a fall-off glissando from it
            prev = [ch for ch in chords if 2 * sp < g.x - ch[0].x < 5.5 * sp]
            # (a long line: one segment after the other)
            before = [k for k in links.kind('articulation') if k.a.c == g.c and k.a in gs and 0 < g.x - k.a.x < 5.5 * sp]
            if before:
                links.add('articulation', g, before[-1].b, (g.x - before[-1].a.x) / sp, 'continued')
            elif prev:
                links.add('articulation', g, prev[-1][0], (g.x - prev[-1][0].x) / sp, 'after')
                if 'falloff' not in prev[-1][0].artic:
                    prev[-1][0].artic.append('falloff')
            continue
        cand = [ch for ch in chords if off_centre(ch, gx) < 1.2 * sp]
        if a.startswith('fermata'):
            # over a final note printed as two breves side by side: on the second, where it ends
            cand = [c for ch in chords for c in chords
                    if 0 < c[0].x - ch[0].x < 1.5 * ch[0].w and ch[0].x < gx < c[0].x + c[0].w
                    and all(h.kind == 'breve' for h in ch + c)
                    and sorted(h.steps for h in c) == sorted(h.steps for h in ch)] or cand
        if cand:
            # (one glyph may draw several: "accent staccato")
            # (two voices' chords at one x: the one whose notes are nearer)
            off = min(off_centre(ch, gx) for ch in cand)
            ch = min((ch for ch in cand if off_centre(ch, gx) < off + 0.3 * sp), key=lambda ch: min(abs(h.y - g.y) for h in ch))
            ch[0].artic.extend(a.split())
            links.add('articulation', g, ch[0], off_centre(ch, gx) / sp)
        elif a.startswith('fermata'):
            rest_fermatas.append((gx, a, g))  # over a rest (below, once rests are read), or a barline
    return rest_fermatas


def read_rests(gs, sp, hsize, fnt, links):
    """The staff's rests."""
    # rests
    rests = []
    for g in gs:
        if g.c in fnt.RESTS:
            if hsize and g.size < 0.85 * hsize:
                continue
            dots = [d for d in gs if d.c == fnt.DOT and 0 < d.x - g.bbox[2] < 2 * sp and abs(d.y - g.y) < sp]
            rests.append(Rest(x=g.x, y=g.y, dur=fnt.RESTS[g.c] * (2 - F(1, 2 ** len(dots))), glyph=g.c,
                              w=g.bbox[2] - g.bbox[0]))
            for d in dots:
                links.add('dot', d, rests[-1], (d.x - g.bbox[2]) / sp)
    return rests


def place_fermatas(st, chords, rests, bars, sp, rest_fermatas, links):
    """Fermatas over rests, and over barlines: {barline's x: name}."""
    # a fermata with no note under it: over the rest aligned with it, else over the barline at its x (the
    # measure's end, a pause at a phrase end: MusicXML <barline><fermata>)
    bar_fermatas = {}
    for gx, a, g in rest_fermatas:
        cand = [r for r in rests if abs(r.x + r.w / 2 - gx) < 1.2 * sp]
        if cand:
            r = min(cand, key=lambda r: abs(r.x + r.w / 2 - gx))
            r.fermata = a
            links.add('articulation', g, r, abs(r.x + r.w / 2 - gx) / sp)
            continue
        near_bars = [b for b in bars if abs(b - gx) < sp]
        if near_bars:
            bar = min(near_bars, key=lambda b: abs(b - gx))
            bar_fermatas[bar] = a
            links.add('articulation', g, st, abs(bar - gx) / sp, 'barline')
            continue
        # neither: at the end of a line drawn from the chord before it (a fall-off), that chord's, if no rest or
        # barline stands between them
        prev = [ch for ch in chords if ch[0].x < gx]
        if prev and 'falloff' in prev[-1][0].artic and not any(prev[-1][0].x < x < gx for x in [r.x for r in rests] + list(bars)):
            prev[-1][0].artic.append(a)
            links.add('articulation', g, prev[-1][0], (gx - prev[-1][0].x) / sp, 'after')
    return bar_fermatas


def log_unknown(gs, fnt, where, log):
    """Reports the glyphs no table knows."""
    # unknown glyphs
    # (to read a new glyph, add it to its family's data file, fonts/data/*.toml: see `ungrave-glyphs`)
    from .fonts import tables  # (here: the font modules import this one)
    known = tables.known(fnt, tables.STAFF_ROLES)
    unknown = collections.Counter((f"U+{ord(g.c):04X}" if len(g.c) == 1 else repr(g.c)) for g in gs if g.c not in known)
    for c, n in sorted(unknown.items()):
        log(f"{where}: unknown glyph {c} x{n} not read")


def parse_staff(st, gs, stems, barls, beams, sp, hsize, where, log, fnt, links, align_sp=None):
    """Clef, signatures, barlines, chords and rests of one staff of one system. `links`: the system's `LinkGraph`."""
    bars, barstyles, cl, amb = read_barlines(st, gs, barls, sp, fnt)
    repeats, rdots = repeat_barlines(st, gs, sp, fnt, cl)
    every = gs
    gs, dotted = dotted_barlines(st, gs, sp, fnt, rdots)
    for g in every:
        if id(g) in rdots:
            links.add('dot', g, st, rule='barline')
    gs, cx1 = read_clefs(st, gs, sp, fnt, where, log, amb)
    heads = read_heads(st, gs, sp, hsize, fnt)
    accs, keychanges, keyset = key_signatures(st, gs, heads, bars, sp, fnt, align_sp, cx1)
    times = time_signatures(st, gs, sp, fnt)
    heads, accs = drop_ambitus(st, gs, heads, accs, bars, keyset, times, stems, fnt)
    attach_accidentals(heads, accs, sp, fnt, where, log, keyset, links)
    hstem = head_stems(heads, stems, sp, links)
    chords = make_chords(heads, sp, hstem, links)
    dot_owner = dot_owners(gs, heads, sp, hsize, fnt, links)
    chords = split_by_dots(once(chords), gs, sp, fnt, dot_owner, links)
    read_rhythm(gs, chords, beams, sp, fnt, dot_owner, links)
    drop_lone_beams(chords, sp, links)
    two_note_tremolos(chords, beams, sp, links)
    set_beam_types(chords)
    chords = small_chords(chords, bars, sp, where, log, links)
    rest_fermatas = attach_articulations(gs, chords, sp, fnt, dot_owner, links)
    rests = read_rests(gs, sp, hsize, fnt, links)
    bar_fermatas = place_fermatas(st, chords, rests, bars, sp, rest_fermatas, links)
    log_unknown(gs, fnt, where, log)
    return StaffRead(staff=st, bars=bars, barstyles=barstyles, bar_fermatas=bar_fermatas, repeats=repeats,
                     dotted=sorted(dotted), chords=chords, rests=rests, times=times, keychanges=keychanges,
                     time_on_change=True)


def marks_between_staves(sysdata, fnt):
    """Articulations drawn between two staves that stand nearer a chord of the staff next to the one they were read on (a
    piano's staccatos over the lower staff's beam): given to that chord. A mark stands within about a space of the head or
    the stem's tip, centred on the head or the stem; one attached to a chord further off on its own staff, or to none, goes
    to a chord of the next staff where it stands so."""
    links = sysdata.links

    def place(g, ch, sp):
        """(distance across, distance from the chord's end), in staff spaces."""
        x, stem = (g.bbox[0] + g.bbox[2]) / 2, ch[0].stem
        ys = [h.y for h in ch] + ([stem[1]] if stem else [])
        return (min([off_centre(ch, x)] + ([abs(stem[0] - x)] if stem else [])) / sp,
                max(min(ys) - g.y, g.y - max(ys), 0) / sp)
    for i, sd in enumerate(sysdata):
        sp = sd.staff.sp
        for g in sd.glyphs:
            a = fnt.ARTIC.get(g.c)
            if a is None or g.c in fnt.NOTEHEADS or sd.staff.top <= g.y <= sd.staff.yb:
                continue
            if a.startswith(('fermata', 'breath', 'caesura', 'arpeggio', 'falloff')):
                continue
            mine = links.of(g)
            if any(k.kind != 'articulation' for k in mine):
                continue  # (an augmentation dot)
            j = i - 1 if g.y < sd.staff.top else i + 1
            if not 0 <= j < len(sysdata):
                continue
            near = [(place(g, ch, sp), ch) for ch in sysdata[j].chords]
            near = [(p, ch) for p, ch in near if p[0] < 0.7 and p[1] < 1.6]
            if not near:
                continue
            p, ch = min(near, key=lambda n: sum(n[0]))
            if mine:
                h = mine[0].b
                was = place(g, h.chord, sp)
                # (clearly nearer the other: right beside it, much further from its own, or off its own's centre)
                if was[1] < p[1] + 0.7 or was[0] < p[0] - 0.2 \
                        or not (p[1] < 1.2 or was[1] > p[1] + 1.5 or was[0] > p[0] + 0.3):
                    continue
                for word in a.split():
                    h.artic.remove(word)
                links.remove('articulation', g)
            ch[0].artic.extend(a.split())
            links.add('articulation', g, ch[0], p[0], 'next staff')


def cross_staff_beams(system, sysdata, sp):
    """Beams drawn between two staves (a keyboard part's), over the chords of the upper staff with their stems down to it
    and those of the lower one with their stems up: the chords of both are one beam group and one voice, on the staff that
    has most of them (the first one's when even). Sets their values and beams, takes the others (the "guests",
    `Note.home`: the offset of the staff they are printed on) out of their staff, and returns them:
    [(index of the group's staff, chord, the group's chords on it)]."""
    guests = []
    for i, (up, low) in enumerate(zip(sysdata, sysdata[1:])):
        def at(sd, d):
            # {id(beam): (beam, chords)} of the chords whose stem ends at it
            out = {}
            for ch in sd.chords:
                s_ = ch[0].stem
                if s_ and s_[2] == d:
                    for r in ch[0].all_beams:
                        if system[i].yb - sp < r.ymid_at(min(max(s_[0], r.x0), r.x1)) < system[i + 1].top + sp:
                            out.setdefault(id(r), (r, []))[1].append(ch)
            return out
        a, b = at(up, 1), at(low, -1)
        # (primary beams reaching both staves, each of their ends at a stem: one end at a stem of one staff only, since a
        # stem of one staff may also end by chance on a beam of the other)
        done = set()
        for k in a:
            if k not in b or k in done:
                continue
            r = a[k][0]

            def ends(chs, r=r):
                return {e for ch in chs for e, x in (('l', r.x0), ('r', r.x1)) if abs(ch[0].stem[0] - x) < 0.3 * sp}
            ea, eb = ends(a[k][1]), ends(b[k][1])
            if ea | eb != {'l', 'r'} or not (ea - eb or {'l', 'r'} - eb) or not (eb != {'l', 'r'}) and not (ea - eb):
                continue
            if eb == {'l', 'r'} or ea == {'l', 'r'}:
                # all the beam is one staff's: the other's stems must stand clear of its chords
                inner, outer = (a[k][1], b[k][1]) if eb == {'l', 'r'} else (b[k][1], a[k][1])
                if any(abs(c[0].stem[0] - o[0].stem[0]) < sp for c in inner for o in outer):
                    continue
            chs = sorted(a[k][1] + b[k][1], key=lambda ch: ch[0].stem[0])
            rects = {id(r_) for ch in chs for r_ in ch[0].all_beams}
            done |= rects
            for ch in chs:
                h0 = ch[0]
                stem = sysdata.links.ends(h0, 'stem')[0]
                for r_ in h0.all_beams:
                    if r_ not in h0.beam_rects:  # (taken for another staff's: `drop_lone_beams`)
                        sysdata.links.add('beam', r_, stem, rule='across staves')
                old = common.BASE_DUR[h0.kind] / (2 ** h0.beams) * (2 - F(1, 2 ** max(h.dots for h in ch)))
                n = max(len(h0.all_beams), h0.flag_beams)
                new = common.BASE_DUR[h0.kind] / (2 ** n) * (2 - F(1, 2 ** max(h.dots for h in ch)))
                for h in ch:
                    h.beams, h.beam_rects, h.beam_types = n, h0.all_beams, []
                    h.dur = h.dur * new / old
                    h.cross = True
            common.set_beam_types(chs)
            host = i if len(a[k][1]) > len(b[k][1]) or (len(a[k][1]) == len(b[k][1]) and chs[0] in a[k][1]) else i + 1
            other, mine, theirs = (low, a[k][1], b[k][1]) if host == i else (up, b[k][1], a[k][1])
            st = other.staff
            for ch in theirs:
                for h in ch:
                    h.home = 1 if host == i else -1
                    h.clef = st.clef_at(ch[0].x)
                guests.append((host, ch, mine))
            out = {id(ch) for ch in theirs}
            other.chords = [ch for ch in other.chords if id(ch) not in out]
    return guests


def layer_voices(st, sd, sp, log, where):
    """Finale layers: a measure has two voices when a rest is moved off its normal place (above or
    below the staff center) or when an up-stem and a down-stem chord start at the same x. Then voice 1
    = stems up and rests above, voice 2 = stems down and rests below."""
    starts = [st.x0] + sd.bars[:-1]
    for a, b in zip(starts, sd.bars):
        chs = [ch for ch in sd.chords if a - 1 <= ch[0].x < b - 1]
        rs = [r for r in sd.rests if a - 1 <= r.x < b - 1]

        def off(r):
            return (r.y - st.center) / sp
        ups = [ch for ch in chs if ch[0].stem and ch[0].stem[2] < 0]
        downs = [ch for ch in chs if ch[0].stem and ch[0].stem[2] > 0]
        def together(u, d):
            # at one x, or side by side because their notes are a second apart (heads touching: a head width
            # apart) or a unison (the heads can't overlap: the stem-down head starts within half a space after
            # the stem-up head ends, their stems meeting between them; MuseScore leaves a gap of 0.3 sp. One
            # voice's notes the other way round, stem down then stem up, are consecutive notes); or overlapping:
            # consecutive notes of one voice never do (MuseScore shifts crossed voices, the stem-down note above the
            # stem-up one, by less than a head)
            dx = abs(u[0].x - d[0].x)
            gap = min(abs(a.steps - b.steps) for a in u for b in d)
            return dx < 0.5 * sp or dx < 0.8 * u[0].w or (dx <= 1.2 * u[0].w and gap <= 1 and u[0].x < d[0].x) \
                or (gap == 0 and u[0].x < d[0].x <= u[0].x + u[0].w + 0.5 * sp)
        # (a stemless note at the x of a stemmed chord can't be in it: another voice)
        bare = [ch for ch in chs if not ch[0].stem]
        # two stemless notes of one pitch side by side, the second starting inside the first's box (a unison of two
        # voices: MuseScore's final whole notes, 0.93 head widths apart); one voice's consecutive notes stand
        # further apart (Capella's final note printed as two breves 1.08 head widths apart is two notes)
        unisons = [(b1, b2) for i, b1 in enumerate(bare) for b2 in bare[i + 1:]
                   if 0.5 * sp <= abs(b2[0].x - b1[0].x) < b1[0].w
                   and {h.steps for h in b1} & {h.steps for h in b2}]
        # (a rest between two notes of one beam is moved out of the beam's way: in a measure where nothing sounds
        # together that is one voice)
        xs = sorted([r.x for r in rs] + [ch[0].x for ch in chs])
        apart = all(q - p > 0.5 * sp for p, q in zip(xs, xs[1:]))

        def in_beam(r):
            return any(c1[0].x < r.x < c2[0].x and {id(q) for q in c1[0].beam_rects} & {id(q) for q in c2[0].beam_rects}
                       for c1 in chs for c2 in chs)
        two = any(abs(off(r)) > 1.5 and not (apart and in_beam(r)) for r in rs) or any(together(u, d) for u in ups for d in downs) \
            or any(abs(b[0].x - ch[0].x) < 0.5 * sp for b in bare for ch in ups + downs) \
            or any(abs(c1[0].x - c2[0].x) < 0.5 * sp and c1[0].dur != c2[0].dur
                   for i, c1 in enumerate(chs) for c2 in chs[i + 1:]) \
            or bool(unisons) \
            or any(abs(r.x - ch[0].x) < 0.5 * sp for r in rs for ch in chs)
        # (two chords of different values at one x, their stems the same way: one voice has one chord at a time; a
        # rest at the x of a chord, at its normal height too: a half rest under a whole note, a held note over a rest)
        if not two:
            continue
        strong = set()  # chords whose voice comes from another chord at the same x
        for col in cluster([ch[0].x for ch in chs], 0.5 * sp):
            at = [ch for ch in chs if col[0] <= ch[0].x <= col[-1]]
            dirs = {ch[0].stem[2] if ch[0].stem else 0 for ch in at}
            if len(at) == 2 and len(dirs) == 1:
                # two chords at one x with their stems the same way: the upper one is voice 1
                at.sort(key=lambda ch: min(h.y for h in ch))
                vs = [1, 2]
                strong.update(id(ch) for ch in at)
            elif len(at) == 2 and 0 in dirs:
                # a stemless note with a stemmed chord: the stemmed one's voice by its stem (its other notes are
                # beamed or stemmed the same way: MuseScore's half note stem down over a whole note), the stemless
                # one the other voice
                at.sort(key=lambda ch: 0 if ch[0].stem else 1)
                vs = [1, 2] if at[0][0].stem[2] < 0 else [2, 1]
            else:
                vs = [(1 if ch[0].stem[2] < 0 else 2) if ch[0].stem else (1 if min(h.y for h in ch) < st.center else 2)
                      for ch in at]
                if len(at) == 2:
                    strong.update(id(ch) for ch in at)
            for ch, v in zip(at, vs):
                for h in ch:
                    h.voice = v
        for b1, b2 in unisons:
            for ch, v in ((b1, 1), (b2, 2)) if b1[0].x < b2[0].x else ((b1, 2), (b2, 1)):
                for h in ch:
                    h.voice = v
        # chords joined by a beam are one voice: the others follow a chord placed by its neighbour
        groups = collections.defaultdict(list)
        for ch in chs:
            if ch[0].beam_rects:
                groups[id(ch[0].beam_rects[0])].append(ch)
        for g in groups.values():
            vs = {ch[0].voice for ch in g if id(ch) in strong}
            if len(vs) == 1:
                v = vs.pop()
                for ch in g:
                    for h in ch:
                        h.voice = v
        for r in rs:
            # two rests at one x are one per voice: the upper one is voice 1 (one above the other,
            # or the same rest printed twice at one place: Capella)
            pair = [r2 for r2 in rs if abs(r2.x - r.x) < 0.5 * sp]
            if len(pair) == 2:
                pair.sort(key=lambda r2: r2.y)
                r.voice = 1 + next(i for i, r2 in enumerate(pair) if r2 is r)
                continue
            # a rest where one voice has a chord is the other voice's; else its height tells
            at = [ch for ch in chs if abs(ch[0].x - r.x) < 0.5 * sp]
            other = {ch[0].voice for ch in at}
            same = sorted((ch for ch in chs if ch[0].dur == r.dur), key=lambda ch: (ch[0].x < r.x, abs(ch[0].x - r.x)))
            if len(at) == 1 and not at[0][0].stem:
                # a rest with a stemless note (a whole note) at one x: the upper one is voice 1 (MuseScore: a half
                # rest on its ledger line over a whole note above the staff)
                upper = r.y < min(h.y for h in at[0])
                r.voice = 1 if upper else 2
                for h in at[0]:
                    h.voice = 2 if upper else 1
            elif len(other) == 1:
                r.voice = 3 - other.pop()
            elif abs(off(r)) <= 1.5 and same:
                # at its normal height: with the nearest chord (next one first) of the same value
                r.voice = same[0][0].voice
            else:
                r.voice = 2 if off(r) > 0.5 else 1
