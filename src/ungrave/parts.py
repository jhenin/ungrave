"""The parts of a score: which staff of each system belongs to which part, hidden staves, braces and groups."""
import re
import types
from fractions import Fraction as F

import pymupdf

from . import common
from .layout import barlines_through, left_shapes
from .model import Group, Rest, Staff, replace


def assign_parts(allsys, log):
    """Part index of each staff. Systems may show only some staves (hidden empty staves); the system
    with the most staves defines the parts. A system's staves are found by their labels when they have
    them (the staves of a braced part share its label and are told apart by `staffno`), else by
    content (`match_by_content`). Returns (names, abbreviations): the labels seen for each part."""
    def key(sd, label=None):
        return (sd.label if label is None else label, sd.staffno)
    n = max(len(s) for s in allsys)
    full = next(s for s in allsys if len(s) == n)
    names = [sd.label or f"Part {i + 1}" for i, sd in enumerate(full)]
    abbrevs = [None] * n
    for sysdata in allsys:
        if len(sysdata) == n:
            for i, sd in enumerate(sysdata):
                sd.part = i
                if sd is not full[i] and sd.label and sd.label != names[i] and abbrevs[i] is None:
                    abbrevs[i] = sd.label
    profile = PartProfile(full)
    for sysdata in allsys:
        if len(sysdata) == n:
            profile.add(sysdata)  # ranges from every system with all staves first
    prev = list(range(n))
    for sysdata in allsys:
        if len(sysdata) == n:
            prev = list(range(n))
            continue
        # (a label naming several parts, two pianos both "Pno.", identifies none: clefs and ranges tell them apart)
        named = [[k for k in range(n) if sd.label and key(sd) in (key(full[k], names[k]), key(full[k], abbrevs[k]))]
                 for sd in sysdata]
        idx = [ks[0] if len(ks) == 1 else None for ks in named]
        # the score's only braced part (a vocal score's piano) is the system's only brace, whatever its clefs
        pairs = [[i for i, f in enumerate(sds) if f.staffno == 2] for sds in (full, sysdata)]
        if len(pairs[0]) == len(pairs[1]) == 1:
            for d in (-1, 0):
                if idx[pairs[1][0] + d] is None:
                    idx[pairs[1][0] + d] = pairs[0][0] + d
        # a label naming a group of parts ("Sopran" for "Sopran 1", "Sopran 2": they sing together) is the
        # first of them, in staff order
        for j, sd in enumerate(sysdata):
            if idx[j] is None and sd.label and not named[j]:
                lo = max([k for k in idx[:j] if k is not None], default=-1)
                hi = min([k for k in idx[j + 1:] if k is not None], default=n)
                idx[j] = next((k for k in range(lo + 1, hi) if names[k].startswith(sd.label + ' ')
                               and full[k].staffno == sd.staffno), None)
        if None in idx:
            # labels missing or unknown: by clef, range and continuity with the previous system
            idx = profile.match(sysdata, prev, idx, full.groups, named)
            if idx is None:
                log(f"p{sysdata[0].page} s{sysdata[0].sysno}: {len(sysdata)} staves instead of {n} "
                    f"that neither labels nor clefs identify; staves taken from the top")
                idx = list(range(len(sysdata)))
            for i, sd in zip(idx, sysdata):
                if sd.label and names[i] == f"Part {i + 1}":
                    names[i] = sd.label  # a label seen only where the full system has none
        for i, sd in zip(idx, sysdata):
            sd.part = i
        prev = idx
        profile.add(sysdata)
    abbrevs = [a or nm for a, nm in zip(abbrevs, names)]
    return names, abbrevs


class PartProfile:
    """What is known of each part to recognise its staff in a system without labels: its clef (from the
    system with every staff) and its pitch range (mean and count of the noteheads seen so far)."""

    def __init__(self, full):
        self.clefs = [sd.staff.clef for sd in full]
        self.staffno = [sd.staffno for sd in full]
        self.sum = [0.0] * len(full)
        self.cnt = [0] * len(full)

    @staticmethod
    def pitches(sd):
        return [common.DIATONIC.index(s) + 7 * o
                for ch in sd.chords for h in ch for s, o in [common.note_name(h.clef or sd.staff.clef, h.steps)]]

    def add(self, sysdata):
        for sd in sysdata:
            ps = self.pitches(sd)
            self.sum[sd.part] += sum(ps)
            self.cnt[sd.part] += len(ps)

    def match(self, sysdata, prev, fixed, groups=(), named=None):
        """Best order-preserving choice of parts for the system's staves: clefs must match (and the
        staves whose label is known keep their part); then the staff's mean pitch should be near the
        part's, and the parts of the previous system are preferred. `groups`: the staff groups of the system with
        every staff: staves all in one group are preferably the parts of one group, the one of its name ("Coro I",
        also for "Coro I + II"). `named`: per staff the parts its label names ("S." in both choirs): one of them."""
        n, k = len(self.clefs), len(sysdata)
        whole = next((g for g in sysdata.groups if k > 1 and len(g.staves) == k), None)
        worth = []  # per staff, {part it may be: its score}
        for j, (sd, f) in enumerate(zip(sysdata, fixed)):
            ps, ks = self.pitches(sd), named[j] if named else []
            worth.append({})
            for c in range(j, n - k + j + 1):
                if f is not None and f != c or ks and c not in ks or f is None and (
                        self.clefs[c] != sd.staff.clef or self.staffno[c] != sd.staffno):
                    continue
                # (a label naming several parts, "S." of two choirs, is the first's: one choir alone; their ranges are alike)
                worth[j][c] = -2.0 * bool(ks and c != ks[0]) + (c in prev)
                if ps and self.cnt[c]:
                    worth[j][c] -= abs(sum(ps) / len(ps) - self.sum[c] / self.cnt[c]) / 3  # in thirds

        def apart(combo):
            # (the staves of one bracket are of one group: not the sopranos of a choir with the basses of the other)
            out = 0
            for g in sysdata.groups if groups else ():
                if max(g.staves) == len(combo) - 1:
                    mine = {combo[j] for j in g.staves}
                    if 1 < len(mine) < n and not any(mine <= set(f.staves) for f in groups):
                        out += 2 * k
            return out

        def together(combo):
            return sum(k * (2 if g.name == whole.name else 1 if re.match(re.escape(g.name) + r'\b', whole.name) else 0)
                       for g in groups if g.name and whole.name and combo <= set(g.staves)) if whole else 0
        # every choice in order, but for those that can't be better than the best one so far: there are millions for an
        # orchestra with half its staves hidden
        most = together(set())
        ahead = [most] * (k + 1)  # what the staves from j on may add at most
        for j in range(k - 1, -1, -1):
            ahead[j] = ahead[j + 1] + max(worth[j].values(), default=0)
        best = None

        def choose(combo, score):
            nonlocal best
            j = len(combo)
            if best is not None and score + ahead[j] <= best[0] + 1e-9:
                return
            if j == k:
                score += together(set(combo))
                if best is None or score > best[0]:
                    best = (score, combo)
                return
            for c, w in worth[j].items():
                if not combo or c > combo[-1]:
                    choose(combo + [c], score + w - apart(combo + [c]))
        choose([], 0.0)
        return best and best[1]


def full_system(allsys, nparts):
    """A system that shows every staff (not counting staves filled in for hidden ones)."""
    return next((s for s in allsys if len(s) == nparts and not any(sd.filler for sd in s)), None)


def part_groups(allsys, nparts):
    """Staff groups (bracket/square...) of a system with every staff, as part indices (the staves of a
    braced part count as that part), for `score.make_score`."""
    full = full_system(allsys, nparts)
    if not full:
        return []
    return [replace(g, staves=sorted({full[i].part for i in g.staves})) for g in full.groups]


def fill_hidden(allsys, nparts):
    """Systems where some staves are hidden (empty): give the missing parts whole-measure rests,
    with the barlines of a visible staff. A part not seen yet takes the clef of its first system."""
    prev, first = {}, {}
    for sysdata in allsys:
        for sd in sysdata:
            first.setdefault(sd.part, sd.staff)
    for sysdata in allsys:
        have = {sd.part for sd in sysdata}
        for sd in sysdata:
            prev[sd.part] = sd.staff
        ref = sysdata[0]
        for p in range(nparts):
            if p in have:
                continue
            old = prev.get(p, first.get(p))
            st = Staff(ref.staff.yb, ref.staff.x0, ref.staff.x1, ref.staff.sp)
            st.clef = old.clef if old else 'treble'
            st.key = 0 if st.clef in common.PERCUSSION else ref.staff.key  # (no key on a percussion staff)
            starts = [st.x0] + ref.bars[:-1]
            # (no rest after the last barline when the visible staves have nothing there: the space
            # holding a courtesy key or time signature, which build skips)
            last_empty = len(starts) > 1 and not any(
                starts[-1] - 1 <= x for sd in sysdata if sd.part is not None and sd.part in have
                for x in [ch[0].x for ch in sd.chords] + [r.x for r in sd.rests])
            rests = [Rest(x=a + 0.5, dur=F(0), glyph='hidden') for a in (starts[:-1] if last_empty else starts)]
            sysdata.append(replace(ref, part=p, staff=st, chords=[], rests=rests, dyn=[], hairpins=[], words=[],
                                label='', filler=True))
        sysdata.sort(key=lambda sd: sd.part)


def braced_parts(allsys, nparts):
    """Lists of part indices that are the staves of one braced part (staffno 1, 2...), from a system
    with every staff."""
    full = full_system(allsys, nparts)
    braces = []
    for sd in full or []:
        if sd.staffno == 2:
            braces.append([sd.part - 1])
        if sd.staffno > 1:
            braces[-1].append(sd.part)
    return braces


def line_brackets(L, system):
    """Brackets drawn as a thick line left of a system. Returns [Group]."""
    sp, vl, barls, stem_w = L.sp, L.vl, L.barls, L.stem_w
    # brackets over some of the staves (MuseScore: thick vertical lines just left of the system, from the
    # top line of the group's first staff to the bottom line of its last one, wherever it starts); over twice the
    # width of the stems (stem_w may be the barlines' width: MuseScore 3.6 draws a vocal score's barlines staff by
    # staff, as short as stems and more of them on a page; its bracket is 2.4 times as wide as they are)
    thick_brackets = []
    for x, y0, y1, w in vl:
        if w > 2 * stem_w and system[0].x0 - 3 * sp < x < system[0].x0 and y0 < system[-1].yb and y1 > system[0].top:
            cover = [i for i, s_ in enumerate(system) if s_.top >= y0 - sp and s_.yb <= y1 + sp]
            if cover:
                thick_brackets.append(Group(symbol='bracket', staves=cover, barthrough=barlines_through(system, barls, cover)))
    return thick_brackets


def square_brackets(L, system):
    """Square brackets drawn as separate lines left of a system. Returns [Group]."""
    sp, vl, hl, barls, stem_w = L.sp, L.vl, L.hl, L.barls, L.stem_w
    # square brackets (sub-groups) drawn as separate lines: a thin vertical line just left of the system,
    # each end touching a short horizontal hook pointing to the staves
    squares = []
    hooks_ = [(a, b, y) for a, b, y, w in hl if b - a < 1.5 * sp]
    for x, y0, y1, w in vl:
        if w <= stem_w + 0.05 and system[0].x0 - 4 * sp < x < system[0].x0 - 0.5 and all(
                any(abs(y - ye) < 0.5 and abs(a - x) < 0.5 and b > x for a, b, y in hooks_) for ye in (y0, y1)):
            cover = [i for i, s_ in enumerate(system) if s_.top >= y0 - sp and s_.yb <= y1 + sp]
            if cover:
                squares.append(Group(symbol='square', staves=cover, barthrough=barlines_through(system, barls, cover)))
    return squares


def staff_groups(L, system, sysdata, squares, thick_brackets):
    """Sets the system's groups: its brackets drawn as shapes and as lines."""
    P, sp, barls, arcs = L.P, L.sp, L.barls, L.arcs
    # braces (filled curves left of the system covering several staves): the staves are one part,
    # named by the text beside the brace
    # brackets drawn as narrow filled shapes left of the staves (Finale), square brackets as 3-line
    # paths: staff groups of this system (indices in the system), barlines through when barlines
    # cross the gaps between their staves
    sysgroups = []
    shapes = left_shapes(arcs, system, sp)
    for sym, rects in (('bracket', [r for r, brace in shapes if not brace]),
                       ('square', [r for r in P.squares if r.x0 < system[0].x0 - 0.5 and r.width < 2.5 * sp])):
        for rect in rects:
            cover = [i for i, sd in enumerate(sysdata)
                     if rect.y0 - sp <= sd.staff.top and sd.staff.yb <= rect.y1 + sp]
            if not cover:
                continue
            through = all(any(b[1] <= system[i].yb + 0.5 and b[2] >= system[i + 1].top - 0.5 for b in barls)
                          for i in cover[:-1])
            sysgroups.append(Group(symbol=sym, staves=cover, barthrough=through))
    # (a group found both ways, e.g. a square bracket drawn as one path of three lines, is one group)
    # (two lines of one bracket, LilyPond's thick line and the thin one beside it, are one group too)
    seen_ = {(g.symbol, tuple(g.staves)) for g in sysgroups}
    for g in thick_brackets + squares:
        if (g.symbol, tuple(g.staves)) not in seen_:
            seen_.add((g.symbol, tuple(g.staves)))
            sysdata.groups.append(g)
    sysdata.groups += sysgroups
    return shapes


def name_groups(L, system, sysdata, texts, labels):
    """Gives a group the name printed beside its bracket, which is no staff's label."""
    sp = L.sp
    # a group's name ("Coro I"): left of the staves, at the middle of a bracket, between two staves, when each staff
    # of the group has a label of its own
    for g in sysdata.groups:
        sts = [system[i] for i in g.staves]
        if len(sts) < 2:
            continue
        mid = (sts[0].top + sts[-1].yb) / 2
        for t in texts:
            ty = t.y - 0.3 * t.size
            if t.kind not in (None, 'label') or t.x1 > system[0].x0 + 0.5 or abs(ty - mid) > (4 if t.upwards else 2) * sp \
                    or not re.search(r'[^\W\d_]', t.text) or (any(s.top <= ty <= s.yb for s in sts) and not t.upwards) \
                    or not all(any(u is not t for u in labels.get(id(s), ())) for s in sts):
                continue
            g.name = t.text.strip()
            t.kind = 'label'
            t.staff = None
            for s in sts:
                if t in labels[id(s)]:
                    labels[id(s)].remove(t)
            break


def join_braced(L, system, sysdata, texts, labels, shapes):
    """Braces: their staves are one part, named by the text beside the brace."""
    fnt, sp, mus = L.fnt, L.sp, L.mus
    # braces: filled shapes, or brace glyphs (whose bbox is not their extent)
    merged = [r for r, brace in shapes if brace] + [
        pymupdf.Rect(g.x, g.bbox[1], g.bbox[2], g.bbox[3]) for g in mus
        if fnt.BRACE_HEIGHT and g.c in fnt.BRACE_GLYPHS and g.x < system[0].x0
        and system[0].top - sp <= g.y <= system[-1].yb + sp]
    for rect in merged:
        a = types.SimpleNamespace(rect=rect)
        inside = [sd for sd in sysdata if a.rect.y0 - sp <= sd.staff.top and sd.staff.yb <= a.rect.y1 + sp]
        if len(inside) < 2:
            continue
        for k, sd in enumerate(inside, 1):
            sd.staffno = k
            labels.pop(id(sd.staff), None)
        for t in texts:
            if t.kind in (None, 'label', 'lyric') and t.x1 < system[0].x0 + 0.5 \
                    and a.rect.y0 - sp <= t.y <= a.rect.y1 + sp:
                t.kind = 'label'
                t.staff = None
                labels.setdefault(id(inside[0].staff), []).append(t)
        for sd in inside[1:]:
            sd.brace_first = inside[0].staff


def name_staves(system, sysdata, labels):
    """Sets each staff's label (its part's name)."""
    # staff labels (part names)
    for st, sd in zip(system, sysdata):
        lst = st if sd.brace_first is None else sd.brace_first
        sd.label = " ".join(t.text.strip() for t in sorted(labels.get(id(lst), []), key=lambda t: t.y))
