"""The staves and systems of a page, and the lines that belong to them: barlines against stems, brackets and braces,
multi-measure rests."""
import collections

import pymupdf

from .apart import move_codas
from .model import Staff, VLine


def left_shapes(arcs, system, sp):
    """Filled curved shapes left of a system: braces (possibly drawn in two halves, merged here when they
    touch) and brackets. Returns [(rect, is_brace)]. A bracket's hooks reach about a staff space above
    its first staff and below its last one; a brace runs from the top line to the bottom line."""
    shapes = []
    for a in sorted((a for a in arcs if a.rect.x0 < system[0].x0 - 0.5), key=lambda a: a.rect.y0):
        r = pymupdf.Rect(a.rect)
        if shapes and r.y0 <= shapes[-1].y1 + 1 and r.x0 < shapes[-1].x1 and r.x1 > shapes[-1].x0:
            shapes[-1] |= r
        else:
            shapes.append(r)
    out = []
    for r in shapes:
        cover = [st for st in system if r.y0 - sp <= st.top and st.yb <= r.y1 + sp]
        # (a one-line staff's drawn extent is its line: `bar0`/`bar1`)
        hooks = bool(cover) and cover[0].bar0 - r.y0 > 0.5 * sp and r.y1 - cover[-1].bar1 > 0.5 * sp
        out.append((r, not hooks))
    return out


class PageLayout:
    """A page's staves and systems, and which of its symbols and lines belong to which: what the reading of its texts and
    systems works on."""

    def __init__(self, P, fnt, staves):
        self.P, self.fnt = P, fnt  # what the page draws (`PageGraphic`), and the font profile it is read with
        self.mus, self.hl, self.vl, self.beams, self.arcs = P.symbols, P.hlines, P.vlines, P.beams, P.arcs
        self.staves = staves  # top to bottom
        self.systems = []  # [[Staff]]
        self.sp = sorted(s.sp for s in staves)[len(staves) // 2]  # the page's staff space
        self.mixed_sizes = any(abs(s.sp - self.sp) > 0.02 * self.sp for s in staves)
        self.hsize = None  # normal notehead size
        self.hrel = None  # the same per staff space, with staves of several sizes
        self.by_staff = {}  # {id(staff): [Glyph]}
        self.stem_w = 0  # usual width of a stem
        self.thin_bars = (0, 0)  # `thin_barlines`
        self.drawn_stems = []  # `split_drawn_notes`
        self.lyric_staves = set()  # ids of the staves with lyrics
        self.verses = set()  # ids of the texts of other verses, in a font of their own (`texts.verse_rows`)
        self.dynamics = {}  # `links.dynamic_votes`
        self.stems = []  # [VLine]
        self.barls = []  # [VLine]: the lines that may be barlines
        self.jumps = []  # [Jump] (`jumps.find_jumps`)
        self.mmrests = {}  # multi-measure rests (`multi_rests`)
        self._staff_of = {}

    def has_music(self):
        """Whether any symbol is a note or a rest."""
        return any(g.c in self.fnt.NOTEHEADS or g.c in self.fnt.RESTS for g in self.mus)

    def staff_of(self, y):
        """The staff nearest to height y."""
        st = self._staff_of.get(y)
        if st is None:
            st = self._staff_of[y] = min(self.staves, key=lambda s: (s.dist(y), abs(s.center - y)))
        return st

    def staff_hsize(self, ssp):
        """The normal notehead size of a staff whose space is `ssp`."""
        return round(self.hrel * ssp, 1) if self.mixed_sizes and self.hrel else self.hsize


def find_staves(hl, vl=()):
    """Staves = 5 equally spaced horizontal lines with the same extent. MuseScore draws staff lines
    in one segment per measure; collinear touching segments are merged first. With the page's vertical
    lines `vl`, also one-line staves (percussion, `one_line_staves`)."""
    pieces = []
    for x0, x1, y, w in hl:
        if x1 - x0 < 8:
            continue  # not a staff line piece (e.g. the end of a bracket touching the top line)
        pieces.append((x0, x1, y, w))
    lines = []
    # (rows: not heights rounded, which put the pieces of one line on either side of a limit)
    for segs in rows_of(pieces, 0.05):
        # (a short piece of another width than the row's longest line is not part of it: Encore's bracket hook, a
        # 6 pt hairline touching the start of a staff's top line, had made it longer than the other four)
        w0 = max(segs, key=lambda s_: s_[1] - s_[0])[3]
        segs = [s_ for s_ in segs if s_[1] - s_[0] >= 30 or w0 <= 0 or 1 / 1.5 <= s_[3] / max(w0, 1e-6) <= 1.5]
        y = sum(s_[2] for s_ in segs) / len(segs)
        segs = [s_[:2] for s_ in segs]
        segs.sort()
        cur = list(segs[0])
        for a, b in segs[1:]:
            if a <= cur[1] + 0.5:
                cur[1] = max(cur[1], b)
            else:
                lines.append((cur[0], cur[1], y))
                cur = [a, b]
        lines.append((cur[0], cur[1], y))
    lines = [l for l in lines if l[1] - l[0] > 30]
    lines.sort(key=lambda l: (l[2], l[0]))
    staves, used = [], set()
    for i, (x0, x1, y) in enumerate(lines):
        if i in used:
            continue
        same = [j for j, l in enumerate(lines) if j > i and j not in used
                and abs(l[0] - x0) < 1 and abs(l[1] - x1) < 1 and 0 < l[2] - y < 80]
        if not same:
            continue
        for j0 in same:
            sp = lines[j0][2] - y
            if sp < 2:
                continue
            run = [i]
            for k in range(1, 5):
                nxt = next((j for j in same if abs(lines[j][2] - (y + k * sp)) < 0.1 * sp), None)
                if nxt is None:
                    break
                run.append(nxt)
            if len(run) == 5:
                used.update(run)
                # the staff space over the four gaps (one gap alone carries the rounding of the lines)
                staves.append(Staff(lines[run[-1]][2], x0, x1, (lines[run[-1]][2] - lines[run[0]][2]) / 4))
                break
    if vl:
        staves += one_line_staves([l for i, l in enumerate(lines) if i not in used], staves, vl)
    staves.sort(key=lambda s: s.yb)
    return staves


def rows_of(pieces, tol):
    """The horizontal pieces (x0, x1, y, width) in rows: each within `tol` of the next one up."""
    rows, y = [], None
    for p in sorted(pieces, key=lambda p: p[2]):
        if y is None or p[2] - y > tol:
            rows.append([])
        rows[-1].append(p)
        y = p[2]
    return rows


def one_line_staves(lines, staves, vl):
    """One-line staves (percussion): a long horizontal line, not one of a five-line staff, as long as a
    five-line staff of the page and starting where it starts, crossed by a vertical line at its end (its closing
    barline, a thick one included). The staff space is the five-line staves' (Finale draws the barlines of a one-line staff a space
    beyond its line)."""
    if not staves:
        return []
    sp = sorted(s_.sp for s_ in staves)[len(staves) // 2]
    out = []
    for x0, x1, y in lines:
        if not any(abs(s_.x0 - x0) < 1 and abs(s_.x1 - x1) < 1 for s_ in staves):
            continue
        if any(s_.top - sp < y < s_.yb + sp for s_ in staves):
            continue  # a ledger-like line at a staff (e.g. a volta or a line over it)
        if not any(abs(vx - x1) < 1 + w / 2 and vy0 < y - 0.4 * sp and vy1 > y + 0.4 * sp for vx, vy0, vy1, w in vl):
            continue
        out.append(Staff(y + 2 * sp, x0, x1, sp, lines=1))
    return out


KEPT_TEXTS = ('used', 'lyric', 'label', 'header', 'tempo', 'tempo-part', 'volta', 'figure', 'jump')


def kept_extent(staves, mus, texts, sp, P=None):
    """Box (x0, y0, x1, y1) of what the reading of a page keeps, for the page margins (`common.page_layout`):
    the staves' lines, the music glyphs (their x extent; a glyph's box may be line-height tall, so a space around
    its origin vertically), the texts of kinds that are written (`KEPT_TEXTS`; not page numbers, their span's box
    to its baseline) and, from the page's drawing `P`, arcs (ties, slurs, braces) and the vertical lines at the
    staves (barlines, stems, a system's bracket). Left out: printer's marks, footers, measure numbers, images."""
    boxes = [(st.x0, st.bar0, st.x1, st.bar1) for st in staves]
    boxes += [(g.bbox[0], g.y - sp, g.bbox[2], g.y + sp) for g in mus]
    boxes += [(t.x0, t.y - t.size if t.top is None else t.top, t.x1, t.y) for t in texts if t.kind in KEPT_TEXTS
              and not (t.kind == 'header' and t.text.strip().isdigit())]
    if P is not None:
        boxes += [tuple(a.rect) for a in P.arcs]
        boxes += [(x - w / 2, y0, x + w / 2, y1) for x, y0, y1, w in P.vlines
                  if any(st.x0 - 3 * st.sp <= x <= st.x1 + st.sp and y0 < st.bar1 and y1 > st.bar0 for st in staves)]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def split_incipits(staves):
    """(staves, incipits): an incipit is a short staff left of the first system's staves, at the same
    height as one of them, within a staff space (the original clefs and notes of an early-music edition;
    LilyPond sets them up to ~0.6 sp off)."""
    incipits = [s_ for s_ in staves if any(o is not s_ and abs(o.yb - s_.yb) < s_.sp and o.x0 > s_.x1
                                            for o in staves)]
    return [s_ for s_ in staves if s_ not in incipits], incipits


def group_systems(staves, vl, mus, fnt):
    """Consecutive staves with the same horizontal extent form a system when a vertical line or a
    bracket/brace glyph at their left edge joins them."""
    systems = []
    for st in staves:
        if systems:
            prev = systems[-1][-1]
            same = abs(prev.x0 - st.x0) < 1 and abs(prev.x1 - st.x1) < 1
            joined = any(abs(x - st.x0) < 3 * st.sp and y0 <= prev.yb + 0.5 and y1 >= st.top - 0.5 for x, y0, y1, w in vl) \
                or any(g.c in fnt.BRACE_GLYPHS and g.x < st.x0 and g.bbox[1] <= prev.yb
                       and g.bbox[3] >= st.top for g in mus)
            if same and joined:
                systems[-1].append(st)
                continue
        systems.append([st])
    return systems


def cluster(xs, tol):
    out = []
    for x in sorted(xs):
        if out and x - out[-1][-1] < tol:
            out[-1].append(x)
        else:
            out.append([x])
    return out


def multi_rests(staves, hl, barls, beams, mus, texts, sp, fnt, stems=()):
    """Multi-measure rests: a thick horizontal bar (H-bar, 0.4 to 1.5 spaces thick, longer than 3) on a staff's
    middle line, usually closed by a short vertical stroke at each end (2 spaces tall, centred on the middle line:
    not barlines), with the number of measures above the staff over its middle (time-signature digits of the music
    font, or a text). A level beam of two notes lying on the middle line, with a duplet's "2" above, is no H-bar: stems reach
    its ends from beyond the end strokes' height. {id(staff): [dict(x0, x1, n, ends, digits, beam)]}; the number's text
    spans become 'used'."""
    out = {}
    # (a filled bar is level: its thickness at both ends is its box's height; a slanted beam's box is taller)
    cands = [(a, b, y, w, None) for a, b, y, w in hl] + \
        [(r.x0, r.x1, (r.y0 + r.y1) / 2, r.height, r) for r in beams
         if abs(r.thickness_at(r.x0 + 0.5) - r.height) < 0.1 and abs(r.thickness_at(r.x1 - 0.5) - r.height) < 0.1]
    for st in staves:
        s = st.sp
        for a, b, y, w, beam in cands:
            if not (0.4 * s <= w <= 1.5 * s and b - a > 3 * s and abs(y - st.center) < 0.3 * s
                    and st.x0 < a and b <= st.x1 + 0.5):
                continue
            if beam is not None and any(abs(v[0] - x) < 0.3 * s and max(st.center - v[1], v[2] - st.center) > 1.5 * s
                                        for v in stems for x in (a, b)):
                continue
            # the number: digits centred over the bar, above the staff (within 4 spaces)
            mid = (a + b) / 2
            digits = sorted((g for g in mus if g.c in fnt.TIME_DIGITS and st.top - 4 * s < g.y < st.top + 0.5 * s
                             and abs(g.x - mid) < 3 * s), key=lambda g: g.x)
            n = int(''.join(str(fnt.TIME_DIGITS[g.c]) for g in digits)) if digits else None
            if n is None:
                ts = [t for t in texts if t.text.strip().isdigit() and st.top - 4 * s < t.y < st.top + 0.5 * s
                      and abs((t.x0 + t.x1) / 2 - mid) < 2 * s]
                if ts:
                    n = int(ts[0].text.strip())
                    ts[0].kind = 'used'
            if not n:
                continue
            ends = [v for v in barls if (abs(v[0] - a) < 1 or abs(v[0] - b) < 1) and v[2] - v[1] < 3.5 * s
                    and abs((v[1] + v[2]) / 2 - st.center) < 0.5 * s]
            out.setdefault(id(st), []).append(dict(x0=a, x1=b, n=n, ends=ends, digits=digits, beam=beam))
    return out


def inside(st, x):
    """Is a vertical at x a barline of this staff, not the line at its start? (The start's stands up to 0.15 sp in it, the first
    barlines beyond 4 sp; the closing one up to 0.1 sp past its end.)"""
    return st.x0 + 0.5 * st.sp < x <= st.x1 + 0.2 * st.sp


def staff_barlines(st, barls, sp):
    """The verticals crossing the whole staff (its barlines, as `parse_staff` takes them)."""
    return [v for v in barls if v[1] <= st.bar0 + 0.2 * sp and v[2] >= st.bar1 - 0.2 * sp and inside(st, v[0])]


def tick_barlines(system, barls, sp, thin=(), mensur=None):
    """Barlines of early-music editions that don't cross the staves: short ones (tick or short styles: a stroke
    of barline width shorter than the staff, within it or across its top line, at the same x on every staff of
    the system) and ones between the staves (Mensurstriche, across every gap). Returned as verticals over
    each staff. `mensur`, a list, gets (x, staff) of the Mensurstriche."""
    def ticks(st):
        return [v for v in barls if 1 * sp < v[2] - v[1] < 3.5 * sp and st.top - 1.5 * sp < v[1] and v[2] < st.yb + 0.5 * sp
                and inside(st, v[0])]
    xs = [ticks(st) for st in system]
    out = []
    for v in xs[0]:
        if all(any(abs(v[0] - w[0]) < 0.5 for w in o) for o in xs[1:]):
            out += [(v[0], st.top, st.yb, v[3]) for st in system]
    # barlines between the staves (Mensurstriche): a stroke across a gap, from one staff's bottom line to the
    # next one's top line (as thin as a stem, Capella, or dashed, LilyPond: `thin`), at the same x in consecutive gaps (two at
    # least, or the only gap): a barline of each staff around them (a continuo staff below may have its own)
    def gap(a, b):
        return [v for v in list(barls) + list(thin) if abs(v[1] - a.yb) < 0.5 * sp and abs(v[2] - b.top) < 0.5 * sp
                and inside(a, v[0])]
    gaps = [gap(a, b) for a, b in zip(system, system[1:])]
    done = [w[0] for w in out]
    for v in sorted({round(v[0], 1): v for g in gaps for v in g}.values()):
        if any(abs(v[0] - x) < 0.5 for x in done):
            continue
        done.append(v[0])
        has = [any(abs(v[0] - w[0]) < 0.5 for w in g) for g in gaps]
        i = 0
        while i < len(has):
            if not has[i]:
                i += 1
                continue
            j = i
            while j < len(has) and has[j]:
                j += 1
            if j - i >= 2 or len(has) == 1:
                out += [(v[0], st.top, st.yb, v[3]) for st in system[i:j + 1]]
                if mensur is not None:
                    mensur += [(v[0], st) for st in system[i:j + 1]]
            i = j
    return out


def missing_barlines(system, barls, sp):
    """Barlines a staff lacks where every other staff of the system (at least two) has one: measures line up
    across a system, so the source left it out (NoteWorthy drew one short of the staff below). Returned as
    verticals over the staff lacking it."""
    if len(system) < 3:
        return []
    xs = [[v[0] for v in staff_barlines(st, barls, sp)] for st in system]
    out = []
    for i, st in enumerate(system):
        others = [x for j, x in enumerate(xs) if j != i]
        for x in others[0]:
            if all(any(abs(x - y) < 1 for y in o) for o in others[1:]) and not any(abs(x - y) < 1 for y in xs[i]) \
                    and inside(st, x):
                w = next(v[3] for v in barls if abs(v[0] - x) < 1)
                out.append((x, st.top, st.yb, w))
    return out


def thin_barlines(L):
    """(probable barlines as thin as stems, probable barlines in all) of a page: lines spanning a staff with no notehead at
    either end. On the scores seen, either all of a page's are as thin as its stems (Finale, Capella, Finale with Opus
    fonts) or none are."""
    _, bars = same_width_verticals(L.vl, L.staves, L.sp, L.mus, L.fnt)
    return sum(1 for v in bars if v[3] <= L.stem_w + 0.05), len(bars)


def small_stem(v, mus, sp, hsize, fnt):
    """Whether a vertical line under a stem's usual length is a grace note's: at the edge of a small notehead, one
    end at its height."""
    x, y0, y1, _ = v
    return 1.2 * sp < y1 - y0 <= 1.5 * sp and any(
        g.c in fnt.NOTEHEADS and g.size < 0.85 * hsize and min(abs(x - g.x), abs(x - g.bbox[2])) < 0.9
        and min(abs(g.y - y0), abs(g.y - y1)) < 0.5 * sp for g in mus)


def same_width_verticals(vl, staves, sp, mus, fnt):
    """Stems and barlines when they have the same line width (Finale, Capella): a barline covers a whole
    staff and has no notehead at either end."""
    heads = [g for g in mus if g.c in fnt.NOTEHEADS]
    stems, barls = [], []
    for v in vl:
        x, y0, y1, w = v
        bar = any(st.x0 - 0.5 <= x <= st.x1 + 0.5 and y0 <= st.bar0 + 0.2 * st.sp and y1 >= st.bar1 - 0.2 * st.sp
                  for st in staves)
        if bar and any(g.x - 0.8 < x < g.bbox[2] + 0.8  # (at either edge of the head, or inside it: Sibelius)
                       and (abs(g.y - y0) < 0.6 * sp or abs(g.y - y1) < 0.6 * sp) for g in heads):
            bar = False
        if bar:
            barls.append(v)
        elif y1 - y0 > 1.5 * sp:
            stems.append(v)
    return stems, barls


def barlines_through(system, barls, cover):
    """Whether barlines are drawn through the gaps between the staves `cover` of a system."""
    return all(any(b[1] <= system[i].yb + 0.5 and b[2] >= system[i + 1].top - 0.5 for b in barls)
               for i in cover[:-1])


def drop_incipits(P, staves):
    """The staves without the incipits; what is drawn on an incipit (original clefs and first notes) is not part of the
    music."""
    staves, incipits = split_incipits(staves)
    if incipits:
        def on_incipit(x, y):
            return any(s_.x0 - 0.5 * s_.sp <= x <= s_.x1 + 0.5 * s_.sp and s_.top - 4 * s_.sp <= y <= s_.yb + 4 * s_.sp
                       for s_ in incipits)
        P.symbols[:] = [g for g in P.symbols if not on_incipit(g.x, g.y)]
        P.texts[:] = [t for t in P.texts if not on_incipit(t.x0, t.y)]
    return staves


def split_drawn_notes(mus, fnt):
    """Notes drawn as one glyph (head and stem) become their notehead; returns [(glyph, 'up' | 'down')], whose stems
    `add_drawn_stems` adds to the page's. A character another staff role also claims is that (a family extending another
    may give it another meaning)."""
    drawn_stems = []
    if fnt.NOTES:
        heads_of = {}
        for c, k in fnt.NOTEHEADS.items():
            heads_of.setdefault(k, c)
        other = set(fnt.NOTEHEADS) | set(fnt.RESTS) | set(fnt.ACCID) | set(fnt.CLEFS) | set(fnt.TIME_DIGITS) \
            | set(fnt.TIME_SYMBOLS) | set(fnt.FLAGS) | set(fnt.ARTIC) | set(fnt.DYN) | set(fnt.IGNORED) \
            | set(fnt.TREMOLOS)
        for g in mus:
            if g.c in fnt.NOTES and g.c not in other and fnt.NOTES[g.c][0] in heads_of:
                kind, way = fnt.NOTES[g.c][:2]
                drawn_stems.append((g, way))
                g.c = heads_of[kind]
    return drawn_stems


def head_staff(L, g):
    """Staff of a notehead: the nearest one, unless the head lies outside it and the ledger lines it
    would need there are missing while the other neighbouring staff needs none (or has them)."""
    staves, hl, staff_of = L.staves, L.hl, L.staff_of
    st0 = staff_of(g.y)
    if st0.dist(g.y) < 1.2 * st0.sp:
        return st0
    hw = g.bbox[2] - g.bbox[0]

    def ledgers_ok(s_):
        need = int((s_.dist(g.y) + 0.25 * s_.sp) // s_.sp)
        if need == 0:
            return True
        lo, hi = sorted((g.y, s_.top if g.y < s_.top else s_.yb))
        # short lines across the head's x between it and the staff (staff lines are longer)
        have = sum(1 for x0, x1, y, w in hl if x1 - x0 < 4 * s_.sp and x0 < g.x + hw and x1 > g.x
                   and lo - 0.3 * s_.sp < y < hi + 0.3 * s_.sp)
        return have >= need
    if ledgers_ok(st0):
        return st0
    # (up to 8 sp away: the ledger lines drawn are the evidence; MuseScore's high chords over a piano's right
    # hand stand 5 sp above it, 4 below the system above)
    others = [s_ for s_ in staves if s_ is not st0 and s_.dist(g.y) < 8 * s_.sp and ledgers_ok(s_)]
    return min(others, key=lambda s_: s_.dist(g.y)) if others else st0


def note_sizes(L):
    """Sets the normal notehead size."""
    fnt, staff_of, mus = L.fnt, L.staff_of, L.mus
    # glyph sizes: the normal size is the most common notehead size (smaller ones: grace/cue notes); with staves of
    # several sizes, the most common size per staff space, times each staff's own (`staff_hsize`)
    hsize = collections.Counter(round(g.size, 1) for g in mus if g.c in fnt.NOTEHEADS).most_common(1)
    hsize = hsize[0][0] if hsize else None
    hrel = collections.Counter(round(g.size / staff_of(g.y).sp, 2) for g in mus if g.c in fnt.NOTEHEADS).most_common(1)
    hrel = hrel[0][0] if hrel else None
    L.hsize, L.hrel = hsize, hrel


def drop_number_commas(L):
    """Drops the commas that belong to a tuplet number."""
    fnt, sp, mus = L.fnt, L.sp, L.mus
    # a breath-mark glyph beside a tuplet number is part of its marking (Encore draws a ',' by each of its numbers)
    tup = [g for g in mus if g.c in fnt.TUPLET_DIGITS]
    if tup:
        mus = [g for g in mus if not (fnt.ARTIC.get(g.c) == 'breath' and any(
            abs(t.x - g.x) < 3.75 * sp and abs(t.y - g.y) < 6.25 * sp for t in tup))]
    L.mus = mus


def assign_symbols(L):
    """Sets `L.by_staff`: the symbols of each staff."""
    fnt, staves, staff_of, vl, mus = L.fnt, L.staves, L.staff_of, L.vl, L.mus
    by_staff = collections.defaultdict(list)
    staff_by_head = {id(g): head_staff(L, g) for g in mus if g.c in fnt.NOTEHEADS}
    heads_ = [g for g in mus if g.c in fnt.NOTEHEADS]

    def dot_staff(g):
        """Staff of a dot outside the staves: that of the head it follows (just left of it, about its height: an
        augmentation dot), else the nearest."""
        st0 = staff_of(g.y)
        if st0.dist(g.y) < 1.2 * st0.sp:
            return st0
        hs = [h for h in heads_ if 0 < g.x - h.x < 3 * st0.sp and abs(h.y - g.y) < 0.6 * st0.sp]
        return staff_by_head[id(max(hs, key=lambda h: h.x))] if hs else st0
    def flag_staff(g):
        """Staff of a flag outside the staves: that of the head at the other end of the stem ending at it (a flag
        between two staves may be nearer the other one), else the nearest."""
        st0 = staff_of(g.y)
        if st0.dist(g.y) == 0:
            return st0
        for x, y0, y1, _ in vl:
            if abs(x - g.x) < 1 and min(abs(y0 - g.y), abs(y1 - g.y)) < 0.75 * st0.sp:
                end = y1 if abs(y0 - g.y) < abs(y1 - g.y) else y0
                hs = [h for h in heads_ if h.x - 1 <= x <= h.bbox[2] + 1 and abs(h.y - end) < 0.6 * st0.sp]
                if hs:
                    return staff_by_head[id(hs[0])]
        return st0
    for g in mus:
        above = [s_ for s_ in staves if s_.yb < g.y]
        if g.c == fnt.DOT:
            by_staff[id(dot_staff(g))].append(g)
        elif g.c in fnt.FLAGS:
            by_staff[id(flag_staff(g))].append(g)
        elif g.c in fnt.CLEF8 and above:
            # an octave '8' under a clef belongs to the staff above it, even when nearer the next one
            by_staff[id(max(above, key=lambda s_: s_.yb))].append(g)
        elif g.c in fnt.NOTEHEADS:
            by_staff[id(staff_by_head[id(g)])].append(g)
        elif fnt.ARTIC.get(g.c) in ('fermata', 'fermata-below') and staff_of(g.y).dist(g.y) > 0:
            # a fermata outside the staves: an upright one is over the staff below it, an inverted one
            # under the staff above it (whichever is nearer)
            up = fnt.ARTIC[g.c] == 'fermata'
            side = [s_ for s_ in staves if (s_.top > g.y if up else s_.yb < g.y) and s_.dist(g.y) < 6 * s_.sp]
            by_staff[id(min(side, key=lambda s_: s_.dist(g.y)) if side else staff_of(g.y))].append(g)
        else:
            by_staff[id(staff_of(g.y))].append(g)
    L.by_staff = by_staff


def scale_widths(L):
    """Brings the widths of the vertical lines to the page's size."""
    staves, sp, mixed_sizes, vl = L.staves, L.sp, L.mixed_sizes, L.vl
    # line widths scale with their staff (a smaller staff's stems and barlines are thinner: MuseScore's small
    # staves): on a page with staves of several sizes, each vertical line's width is taken at the page's size,
    # scaled by the staff it covers most (or the nearest), so that stems and barlines are told apart on every staff
    if mixed_sizes:
        def scaled(v):
            st_ = max(staves, key=lambda s_: min(v[2], s_.yb) - max(v[1], s_.top))
            return VLine(v[0], v[1], v[2], v[3] * sp / st_.sp)
        vl = [scaled(v) for v in vl]
    L.vl = vl


def split_verticals(L, conv):
    """Sets the stems and the lines that may be barlines."""
    fnt, staves, sp, hsize, vl, mus, stem_w = L.fnt, L.staves, L.sp, L.hsize, L.vl, L.mus, L.stem_w
    # stems (thin vertical lines) and barlines (thicker ones spanning a whole staff; as thin as stems where the page shows
    # it, or, without any on the page, the score)
    thin, bars = L.thin_bars if L.thin_bars[1] else conv.thin_bars
    verticals = fnt.verticals or (same_width_verticals if thin > bars / 2 else None)
    if verticals:
        stems, barls = verticals(vl, staves, sp, mus, fnt)
    else:
        # (as long as stems, in the staff space of their own staff: a piano's small staves under the voices')
        stems = [v for v in vl if v[3] <= stem_w + 0.05
                 and v[2] - v[1] > 1.5 * min(sp, L.staff_of((v[1] + v[2]) / 2).sp)]
        barls = [v for v in vl if v[3] > stem_w + 0.05]
        # barlines as thin as stems (Finale's drawing with another program's font: only its final barlines
        # are thicker): a line running exactly from a staff's top line to its bottom line, with no notehead
        # at either end (a stem as long reaches past the staff, to its notehead or beam)
        thin_bars = [v for v in same_width_verticals([v for v in vl if v[3] <= stem_w + 0.05], staves, sp, mus, fnt)[1]
                     if any(abs(v[1] - st.top) < 0.2 * st.sp and abs(v[2] - st.yb) < 0.2 * st.sp for st in staves)]
        if thin_bars:
            ids = {id(v) for v in thin_bars}
            barls += thin_bars
            stems = [v for v in stems if id(v) not in ids]
    if hsize:
        ids = {id(v) for v in stems + barls}
        stems += [v for v in vl if id(v) not in ids and v[3] <= stem_w + 0.05 and small_stem(v, mus, sp, hsize, fnt)]
    L.stems, L.barls = stems, barls


def take_multi_rests(L, texts):
    """Sets the multi-measure rests; what draws them is no barline, stem, beam or symbol."""
    fnt, staves, sp, by_staff, hl, stems, barls, beams, mus = L.fnt, L.staves, L.sp, L.by_staff, L.hl, \
        L.stems, L.barls, L.beams, L.mus
    # multi-measure rests (H-bars): before the barlines are used, their end strokes leave them
    mmrests = multi_rests(staves, hl, barls, beams, mus, texts, sp, fnt, stems)
    if mmrests:
        ends = {id(v) for r in mmrests.values() for m in r for v in m['ends']}
        barls = [v for v in barls if id(v) not in ends]
        stems = [v for v in stems if id(v) not in ends]
        gone = {id(g) for r in mmrests.values() for m in r for g in m['digits']}
        for k in by_staff:
            by_staff[k] = [g for g in by_staff[k] if id(g) not in gone]
        bars_ = {id(m['beam']) for r in mmrests.values() for m in r if m['beam'] is not None}
        beams = [b for b in beams if id(b) not in bars_]
    L.mmrests, L.stems, L.barls, L.beams = mmrests, stems, barls, beams


def join_stems(L):
    """Two stems drawn one over the other, with a third voice beside them, become one."""
    fnt, sp, stems, mus = L.fnt, L.sp, L.stems, L.mus
    # three voices at one x, two of them with stems the same way, drawn exactly like a chord (Sibelius
    # draws one stem per voice: two overlapping stems at one x) and a third one with its stem the other
    # way: only two voices are written, so the pair is read as a chord (its stems as one)
    heads_ = [g for g in mus if g.c in fnt.NOTEHEADS]

    def head_at(x, y):
        return any(abs(g.y - y) < 0.6 * sp and -2 * sp < g.x - x < sp for g in heads_)

    def other_way(lo, hi, x):
        # the pair's heads at its bottom end (stems up): a stem starting just below them, going down;
        # at its top end (stems down): one ending just above them
        up, down = head_at(x, hi), head_at(x, lo)
        return any(abs(w[0] - x) < 2 * sp and ((up and not down and hi - sp < w[1] < hi + 3 * sp)
                                               or (down and not up and lo - 3 * sp < w[2] < lo + sp))
                   for w in stems)
    merged = []
    for v in sorted(stems, key=lambda v: (round(v[0], 1), v[1])):
        # (overlapping: it starts within the previous one; stems of two staves at one x don't touch)
        if merged and abs(merged[-1][0] - v[0]) < 0.1 and merged[-1][1] <= v[1] < merged[-1][2] - 0.5 * sp \
                and other_way(merged[-1][1], max(merged[-1][2], v[2]), v[0]):
            merged[-1] = (merged[-1][0], merged[-1][1], max(merged[-1][2], v[2]), merged[-1][3])
        else:
            merged.append(v)
    stems = merged
    L.stems = stems


def add_drawn_stems(L, drawn_stems):
    """Adds the stems of the notes drawn as one glyph (`split_drawn_notes`)."""
    staff_of, stems, stem_w = L.staff_of, L.stems, L.stem_w
    for g, way in drawn_stems:
        # (the engraver's stem: 3.5 spaces from the head's centre, at its right edge going up, its left edge going down)
        gsp = staff_of(g.y).sp
        if way == 'up':
            stems.append((g.bbox[2] - stem_w / 2, g.y - 3.5 * gsp, g.y, stem_w))
        else:
            stems.append((g.x + stem_w / 2, g.y, g.y + 3.5 * gsp, stem_w))


def lay_out_staves(P, fnt):
    """The `PageLayout` of a page: its staves, systems and their symbols, or None when it has no staves. `lay_out_lines`
    completes it, once the score's conventions are known."""
    staves = move_codas(P, fnt, find_staves)
    if not staves:
        return None
    staves = drop_incipits(P, staves)
    drawn_stems = split_drawn_notes(P.symbols, fnt)
    L = PageLayout(P, fnt, staves)
    L.drawn_stems = drawn_stems
    L.systems = group_systems(staves, P.vlines, P.symbols, fnt)
    note_sizes(L)
    drop_number_commas(L)
    assign_symbols(L)
    scale_widths(L)
    widths = collections.Counter(round(w, 2) for x, y0, y1, w in L.vl if y1 - y0 < 4.5 * L.sp).most_common(1)
    L.stem_w = widths[0][0] if widths else 0.1 * L.sp
    if not fnt.verticals:
        L.thin_bars = thin_barlines(L)
    return L


def lay_out_lines(L, conv):
    """Sets the stems, the lines that may be barlines and the multi-measure rests of a page."""
    split_verticals(L, conv)
    take_multi_rests(L, L.P.texts)
    join_stems(L)
    add_drawn_stems(L, L.drawn_stems)
