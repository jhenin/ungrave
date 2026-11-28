"""Encore backend: PDFs exported from Encore (embedded music font with the Sonata character mapping).

The PDF is not rasterized: glyphs of the music font (with their exact positions) and vector
paths (beams, ties, hairpins) are read directly and turned into notation.
"""
import collections
from fractions import Fraction as F
import pymupdf as fitz

# ---------- glyph tables (Sonata mapping) ----------
NOTEHEADS = {'œ': 'black', 'ˆ': 'black', '˙': 'half', 'w': 'whole'}
RESTS = {'Ó': F(2), 'Œ': F(1), '‰': F(1, 2), '≈': F(1, 4), '®': F(1, 8), '∑': F(4), 'î': F(4)}
ACCID = {'b': -1, 'n': 0, '#': 1, 'º': -2, 'Ü': 2}
TUPLET = {'£': 3, '∞': 5, '§': 6, '¶': 7}
ARTIC = {'>': 'accent', '_': 'tenuto', 'U': 'fermata', 'u': 'fermata', ',': 'breath'}
DYN = {'S': 'sf', 'π': 'pp', 'p': 'p', 'P': 'mp', 'F': 'mf', 'f': 'f', 'ƒ': 'ff', 'Ï': 'fff', '∏': 'ppp'}
FLAGS = {'j': 1, 'J': 1, 'k': 2, 'K': 2}  # eighth / sixteenth flags (lowercase: stem up)
STEM = '»«'
STAFF = '='
BAR = 'l'
DIATONIC = 'CDEFGAB'


def note_name(clef, steps):
    # bottom line reference: treble E4, treble8vb E3, bass G2
    base = {'treble': ('E', 4), 'treble8': ('E', 3), 'bass': ('G', 2)}[clef]
    idx = DIATONIC.index(base[0]) + base[1] * 7 + steps
    return DIATONIC[idx % 7], idx // 7


class Glyph:
    __slots__ = ('c', 'x', 'y', 'size', 'font', 'bbox')

    def __init__(self, c, x, y, size, font, bbox):
        self.c, self.x, self.y, self.size, self.font, self.bbox = c, x, y, size, font, bbox

    def __repr__(self):
        return f"{self.c}@({self.x:.1f},{self.y:.1f})"


def read_page(page):
    raw = page.get_text("rawdict")
    glyphs, spans = [], []
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                txt = "".join(c["c"] for c in s["chars"])
                spans.append(dict(font=s["font"], size=round(s["size"], 1), text=txt,
                                  x0=s["bbox"][0], x1=s["bbox"][2], y=s["chars"][0]["origin"][1] if s["chars"] else 0,
                                  chars=[(c["c"], c["origin"][0], c["bbox"][2]) for c in s["chars"]]))
                for c in s["chars"]:
                    glyphs.append(Glyph(c["c"], c["origin"][0], c["origin"][1], s["size"], s["font"], c["bbox"]))
    musfont = collections.Counter(g.font for g in glyphs if g.c == STAFF).most_common(1)[0][0]
    mus = [g for g in glyphs if g.font == musfont]
    texts = [s for s in spans if s["font"] != musfont and s["text"].strip()]
    beams, curves = [], []
    draws = page.get_drawings()
    boxes = [d["rect"] for d in draws if d["type"] == 's' and {it[0] for it in d["items"]} == {'re'} and d["rect"].width > 20]
    for t in texts:
        t['boxed'] = any(b.x0 - 1 <= t['x0'] and t['x1'] <= b.x1 + 1 and b.y0 <= t['y'] <= b.y1 + 1 for b in boxes)
    for d in draws:
        if 'c' in {it[0] for it in d["items"]} and d["type"] == 's':
            curves.append(d["rect"])
    for d in draws:
        kinds = {it[0] for it in d["items"]}
        if d["type"] != 'f' or d.get("fill") != (0.0, 0.0, 0.0):
            continue
        r = d["rect"]
        if kinds == {'l'}:  # slanted beam: parallelogram
            pts = [(pt.x, pt.y) for it in d["items"] for pt in it[1:3]]
            beams.append(Beam(r, pts))
        elif kinds == {'re'} and 1.5 < r.height < 3.5 and r.width > 3 and not any(
                abs(c.x0 - r.x0) < 1.5 and abs(c.x1 - r.x1) < 1.5 and abs(c.y1 - r.y1) < 1.5 for c in curves):
            # horizontal beam drawn as a rectangle (tie bodies are also filled rects, but coincide with a curve)
            beams.append(Beam(r, [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]))
    return mus, texts, beams, curves


def read_hairpins(page):
    """Hairpins: two long, slightly slanted stroked segments sharing one end (the tip); Encore draws each
    segment as its own path. Tip on the left = crescendo, on the right = diminuendo.
    Returns a list of (x_left, x_right, y_tip, kind)."""
    segs = []
    for d in page.get_drawings():
        if d["type"] != 's':
            continue
        for it in d["items"]:
            if it[0] == 'l':
                a, b = it[1], it[2]
                if abs(b.x - a.x) > 15 and 0.5 < abs(b.y - a.y) < abs(b.x - a.x) / 4:
                    segs.append((a, b))
    out, used = [], set()
    for i, (a1, b1) in enumerate(segs):
        for j in range(i + 1, len(segs)):
            if i in used or j in used:
                continue
            a2, b2 = segs[j]
            tip = next((p for p in (a1, b1) for q in (a2, b2) if abs(p.x - q.x) < 0.5 and abs(p.y - q.y) < 0.5), None)
            if tip is None:
                continue
            e1 = b1 if tip is a1 else a1
            e2 = b2 if (abs(a2.x - tip.x) < 0.5 and abs(a2.y - tip.y) < 0.5) else a2
            if abs(e1.x - e2.x) > 1.5 or abs(e1.y - e2.y) < 2:
                continue  # open ends must be vertically aligned and apart
            used.update((i, j))
            kind = 'crescendo' if tip.x < e1.x else 'diminuendo'
            out.append((min(tip.x, e1.x), max(tip.x, e1.x), tip.y, kind))
    return out


class Beam:
    """Filled beam polygon (possibly slanted)."""

    def __init__(self, rect, pts):
        self.x0, self.x1, self.y0, self.y1 = rect.x0, rect.x1, rect.y0, rect.y1
        self.height = rect.height
        self.pts = pts

    def ymid_at(self, x):
        """Vertical centre of the polygon at abscissa x."""
        ys = []
        n = len(self.pts)
        for i in range(n):
            (ax, ay), (bx, by) = self.pts[i], self.pts[(i + 1) % n]
            if ax == bx:
                continue
            if min(ax, bx) - 0.01 <= x <= max(ax, bx) + 0.01:
                ys.append(ay + (by - ay) * (x - ax) / (bx - ax))
        if not ys:
            x = min(max(x, self.x0), self.x1)
            return (self.y0 + self.y1) / 2
        return (min(ys) + max(ys)) / 2


class Note:
    def __init__(self, g, staff):
        self.g, self.x, self.y = g, g.x, g.y
        self.kind = NOTEHEADS[g.c]
        self.steps = round((staff.yb - g.y) / 2)
        self.acc = None
        self.dots = 0
        self.stem = None  # (x, yend, dir)
        self.beams = 0
        self.dur = None
        self.tie_start = False
        self.tie_stop = False
        self.slur = None
        self.lyrics = {}
        self.tuplet = None
        self.artic = []
        self.chord = [self]


class Staff:
    def __init__(self, yb, x0, x1):
        self.yb, self.x0, self.x1 = yb, x0, x1
        self.clef = None
        self.key = 0
        self.items = []  # notes/rests

    @property
    def center(self):
        return self.yb - 8


def near(a, b, tol):
    return abs(a - b) <= tol


def parse_page(page, pageno, log):
    mus, texts, beams, curves = read_page(page)
    hairpins = read_hairpins(page)
    # staves
    rows = collections.defaultdict(list)
    for g in mus:
        if g.c == STAFF:
            rows[round(g.y * 2) / 2].append(g)
    staves = [Staff(y, min(g.x for g in gs), max(g.bbox[2] for g in gs)) for y, gs in sorted(rows.items())]
    assert len(staves) % 4 == 0, f"page {pageno}: {len(staves)} staves"

    def staff_of(y):
        return min(staves, key=lambda s: abs(s.center - y))

    by_staff = collections.defaultdict(list)
    for g in mus:
        if g.c == STAFF:
            continue
        by_staff[id(staff_of(g.y))].append(g)

    systems = [staves[i:i + 4] for i in range(0, len(staves), 4)]

    def sysbars(system, cx):
        xs = sorted(g.x for g in mus if g.c == BAR and system[0].yb - 20 <= g.y <= system[-1].yb + 2 and g.x > cx)
        cl = []
        for x in xs:
            if cl and x - cl[-1][-1] < 3:
                cl[-1].append(x)
            else:
                cl.append([x])
        return [c[-1] for c in cl]
    out = []
    groups = []
    for system in systems:
        # bracket: '[' glyph segments at the left edge; which staves do they cover?
        br = [g for g in mus if g.c == '[' and system[0].yb - 20 <= g.y <= system[-1].yb + 2]
        if br:
            bx = min(g.x for g in br)
            ylo, yhi = min(g.y for g in br) - 16, max(g.y for g in br)
            cover = [i for i, s_ in enumerate(system) if s_.yb - 16 >= ylo - 2 and s_.yb <= yhi + 2]
            # barlines drawn through the gaps between staves?
            gaps = [(system[i].yb, system[i + 1].yb - 16) for i in range(len(system) - 1)]
            bars_x = [g.x for g in mus if g.c == BAR and g.x > bx + 8]
            through = all(any(a < g.y - 8 < b and g.x > bx + 8 for g in mus if g.c == BAR) for a, b in gaps)
            groups.append(dict(symbol='bracket', staves=cover, barthrough=through))
    # classify text spans: lyrics (line just below a staff), staff labels, measure numbers, expressions
    for t in texts:
        if (t["size"] >= 12 and t["x0"] < 20) or t["text"].strip().isdigit():
            continue
        if 9 <= t["size"] <= 11 and not t['boxed']:
            st = max((s_ for s_ in staves if s_.yb + 4 < t["y"] < s_.yb + 40), key=lambda s_: s_.yb, default=None)
            if st is not None:
                t['staff'] = st
                continue
        system = next((sy for sy in systems if sy[0].yb - 50 < t["y"] < sy[-1].yb + 40), None)
        if system:
            t['expr_staff'] = min((s_ for s_ in system if s_.yb - 16 > t["y"] - 6), key=lambda s_: s_.yb,
                                  default=system[-1])
    for si, system in enumerate(systems):
        sysdata = []
        for pi, st in enumerate(system):
            gs = sorted(by_staff[id(st)], key=lambda g: g.x)
            clefg = [g for g in gs if g.c in '&?' and near(g.y, st.yb, 1)]
            cx = clefg[0].x if clefg else st.x0
            st.clef = 'bass' if clefg and clefg[0].c == '?' else ('treble8' if pi == 2 else 'treble')
            bars = sysbars(system, cx)
            if not bars or bars[-1] < st.x1 - 20:
                bars.append(st.x1)  # closing barline drawn with another glyph (e.g. final double bar)
            heads = [Note(g, st) for g in gs if g.c in NOTEHEADS]
            first_head = min([h.x for h in heads] + [st.x1])
            # key signature: accidentals right after the clef, before time sig / first note
            keyacc = [g for g in gs if g.c in 'b#' and cx + 8 < g.x < cx + 40 and g.x < first_head - 8
                      and not any(near(g.y, h.y, 1.5) and 0 < h.x - g.x < 10 for h in heads)]
            st.key = -len([g for g in keyacc if g.c == 'b']) + len([g for g in keyacc if g.c == '#'])
            keyset = {id(g) for g in keyacc}
            # time signatures: digits stacked at yb-12 / yb-4
            tops = [g for g in gs if g.c.isdigit() and near(g.y, st.yb - 12, 1)]
            bots = [g for g in gs if g.c.isdigit() and near(g.y, st.yb - 4, 1)]
            times = []
            for t in tops:
                b = [g for g in bots if near(g.x, t.x, 2)]
                if b:
                    times.append((t.x, int(t.c), int(b[0].c)))
            stems = [g for g in gs if g.c in STEM]
            used_acc = set(keyset)
            for h in heads:
                # accidental
                for g in gs:
                    if g.c in ACCID and id(g) not in keyset and near(g.y, h.y, 1.2) and 0 < h.x - g.x < 11:
                        h.acc = ACCID[g.c]
                        used_acc.add(id(g))
                # dots
                h.dots = len([g for g in gs if g.c == '.' and 4 < g.x - h.x < 14 and -3.5 <= g.y - h.y <= 1.5])
            # mid-system key changes: free-standing accidentals right after a barline
            keychanges = []
            for bx in bars:
                ks_ = [g for g in gs if g.c in 'b#n' and id(g) not in used_acc and bx < g.x < bx + 45
                       and not any(near(g.y, h.y, 1.2) and 0 < h.x - g.x < 11 for h in heads)]
                if ks_:
                    keychanges.append((bx, len([g for g in ks_ if g.c == '#']) - len([g for g in ks_ if g.c == 'b'])))
            # chords: same x heads
            heads.sort(key=lambda h: (h.x, h.y))
            chords = []
            for h in heads:
                if chords and near(chords[-1][0].x, h.x, 1.5):
                    chords[-1].append(h)
                else:
                    chords.append([h])
            # rhythm
            for ch in chords:
                h0 = ch[0]
                # stem: '«' segments = stem up (drawn from the notehead origin; the stem sits at its right edge),
                #       '»' segments = stem down
                ytop, ybot = min(h.y for h in ch), max(h.y for h in ch)
                ss = [g for g in stems if near(g.x, h0.x, 0.8) and ytop - 45 < g.y < ybot + 45]
                up = [g for g in ss if g.c == '«']
                down = [g for g in ss if g.c == '»']
                st_ = None
                if up and len(up) >= len(down):
                    st_ = (h0.x + 5.3, min(g.y for g in up) - 4, -1)
                elif down:
                    st_ = (h0.x, max(g.y for g in down) + 4, 1)
                for h in ch:
                    h.stem = st_
                kind = h0.kind
                nbeam = 0
                ch_beams = []
                if st_:
                    sx, ye, d = st_
                    for r in beams:
                        if r.x0 - 1.5 <= sx <= r.x1 + 1.5 and r.y0 - 12 <= ye <= r.y1 + 12 and r.height < 14:
                            nbeam += 1
                            ch_beams.append(r)
                    # primary beam is the one at the stem tip: lowest for stems down, highest for stems up
                    ch_beams.sort(key=lambda r: -d * r.ymid_at(min(max(sx, r.x0), r.x1)))
                    ylo, yhi = min(h0.y, ye) - 6, max(h0.y, ye) + 6
                    for g in gs:
                        if g.c in FLAGS and (near(g.x, h0.x, 1) or near(g.x, sx, 2)) and ylo <= g.y <= yhi:
                            nbeam = max(nbeam, FLAGS[g.c])
                base = {'whole': F(4), 'half': F(2), 'black': F(1)}[kind] / (2 ** nbeam)
                dots = max(h.dots for h in ch)
                dur = base * (2 - F(1, 2 ** dots))
                for h in ch:
                    h.beams, h.dur, h.chord = nbeam, dur, ch
                    h.beam_rects = ch_beams
                    h.beam_types = []
            # beam types per level: begin/continue/end, or hooks for single-stem stubs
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
            # articulations: glyph horizontally aligned with a chord (breath mark: after the preceding chord)
            for g in gs:
                if g.c not in ARTIC:
                    continue
                if ARTIC[g.c] == 'breath':
                    if any(t.c in TUPLET and abs(t.x - g.x) < 15 and abs(t.y - g.y) < 25 for t in mus):
                        continue  # part of a tuplet marking
                    prev = [ch for ch in chords if ch[0].x < g.x]
                    if prev:
                        max(prev, key=lambda ch: ch[0].x)[0].artic.append('breath')
                    continue
                cand = [ch for ch in chords if abs(ch[0].x - g.x) < 4]
                if not cand and ARTIC[g.c] == 'fermata':
                    # fermata at the end of a line (e.g. after a glissando): goes to the preceding chord
                    cand = [ch for ch in chords if ch[0].x < g.x][-1:]
                if cand:
                    min(cand, key=lambda ch: abs(ch[0].x - g.x))[0].artic.append(ARTIC[g.c])
            # wavy line ('g' segments) starting right after a chord: fall-off glissando
            for ch in chords:
                if any(g.c == 'g' and 8 < g.x - ch[0].x < 22 for g in gs):
                    ch[0].artic.append('falloff')
            # rests
            rests = []
            for g in gs:
                if g.c in RESTS:
                    dots = len([d for d in gs if d.c == '.' and 3 < d.x - g.x < 14 and abs(d.y - g.y) < 6])
                    rests.append(dict(x=g.x, y=g.y, dur=RESTS[g.c] * (2 - F(1, 2 ** dots)), glyph=g.c))
            # dynamics (placed between staves; attach to staff above-or-own)
            dyns = [(g.x, DYN[g.c]) for g in gs if g.c in DYN and g.y > st.yb + 2 or (g.c in DYN and g.y < st.yb - 20)]
            sysdata.append(dict(keychanges=keychanges, page=pageno, sysno=si, staff=st, bars=bars, chords=chords, rests=rests, times=times, dyn=dyns, glyphs=gs))
        # dynamics above a staff belong to that staff; reassign those below staff i (between staves) to staff i+1
        for i, sd in enumerate(sysdata):
            st = sd['staff']
            keep = []
            for x, dname in sd['dyn']:
                gy = next(g.y for g in sd['glyphs'] if g.x == x and g.c in DYN)
                if gy > st.yb and i + 1 < len(sysdata):
                    sysdata[i + 1].setdefault('dyn2', []).append((x, dname))
                else:
                    keep.append((x, dname))
            sd['dyn'] = keep
        for sd in sysdata:
            sd['dyn'] = sd['dyn'] + sd.get('dyn2', [])
            sd['hairpins'] = []
        # hairpins: like dynamics, a hairpin printed between two staves belongs to the staff below it
        for xl, xr, y, kind in hairpins:
            if staff_of(y) not in system:
                continue
            sd = next((d for d in sysdata if d['staff'].yb - 16 > y - 2), sysdata[-1])
            sd['hairpins'].append((kind, xl, xr))
        # tuplets: numeral glyph -> nearest beam group containing it horizontally
        for g in mus:
            if g.c not in TUPLET or staff_of(g.y) not in system:
                continue
            best = None
            for sd in sysdata:
                groups = collections.defaultdict(list)
                for ch in sd['chords']:
                    if ch[0].beam_rects:
                        groups[id(ch[0].beam_rects[0])].append(ch)
                for chs in groups.values():
                    xs = [c[0].stem[0] for c in chs]
                    if min(xs) - 4 <= g.x <= max(xs) + 4 and len(chs) > 1:
                        r = chs[0][0].beam_rects[0]
                        dist = abs(r.ymid_at(min(max(g.x, r.x0), r.x1)) - g.y)
                        if best is None or dist < best[0]:
                            best = (dist, chs)
            if best is None:
                log(f"p{pageno} s{si}: tuplet {TUPLET[g.c]} at x{g.x:.0f} without beam group")
                continue
            n = TUPLET[g.c]
            normal = 1 << (n.bit_length() - 1)
            for ch in best[1]:
                for h in ch:
                    h.dur = h.dur * F(normal, n)
                    h.tuplet = (n, normal)
        # ties / slurs: merge curve halves
        # Encore draws each arc as two halves, each stroked twice; union overlapping/touching pieces
        cv = sorted((r for r in curves if staff_of((r.y0 + r.y1) / 2) in system), key=lambda r: r.x0)
        arcs = []
        for r in cv:
            m = next((a for a in arcs if r.x0 <= a[1] + 2 and r.x1 >= a[0] - 2 and near(a[3], r.y1, 1.5)), None)
            if m:
                m[0], m[1] = min(m[0], r.x0), max(m[1], r.x1)
                m[2] = min(m[2], r.y0)
            else:
                arcs.append([r.x0, r.x1, r.y0, r.y1])
        for a in arcs:
            x0, x1, y0, y1 = a
            st = min(system, key=lambda s: abs(s.center - (y0 + y1) / 2))
            sd = next(d for d in sysdata if d['staff'] is st)
            heads = [h for ch in sd['chords'] for h in ch]
            left = [h for h in heads if -4 <= x0 - h.x <= 12 and abs(h.y - y1) < 14]
            lx = min((h.x for h in left), default=-1)
            right = [h for h in heads if -12 <= h.x - x1 <= 4 and abs(h.y - y1) < 14 and h.x > lx + 3]
            ya = (y0 + y1) / 2
            if left and right:
                l = min(left, key=lambda h: abs(h.y - ya))
                r = min(right, key=lambda h: abs(h.y - ya))
                same = [(a_, b_) for a_ in left for b_ in right if a_.steps == b_.steps and not a_.tie_start]
                if same:
                    a_, b_ = min(same, key=lambda p_: abs(p_[0].y - ya))
                    a_.tie_start = True
                    b_.tie_stop = True
                else:
                    l.slur = 'start'
                    r.slur = 'stop'
            elif left and not any(h.x > max(l_.x for l_ in left) + 3 for h in heads):
                l = min(left, key=lambda h: abs(h.y - ya))
                l.tie_start = True  # continues to next system
            elif right:
                pass  # continuation from previous system; handled by tie_start of previous note
            else:
                log(f"p{pageno} s{si}: unmatched arc {x0:.0f}-{x1:.0f} y{y1:.0f}")
        # lyrics & text (classification done page-wide before the system loop)
        sys_texts = [t for t in texts if t.get('staff') in system]
        for sd in sysdata:
            ex = sorted((t for t in texts if t.get('expr_staff') is sd['staff']), key=lambda t: t['y'])
            merged = []
            for t in ex:
                if merged and abs(merged[-1]['x0'] - t['x0']) < 3 and t['y'] - merged[-1]['y'] < 14:
                    merged[-1]['text'] += '\n' + t['text'].strip()
                    merged[-1]['y'] = t['y']
                else:
                    merged.append(dict(x0=t['x0'], y=t['y'], text=t['text'].strip()))
            sd['words'] = [(m['x0'], m['text']) for m in merged]
        for sd in sysdata:
            st = sd['staff']
            lt = [t for t in sys_texts if t['staff'] is st]
            # split spans into words by spaces, keep x extents
            words = []
            for t in lt:
                cur = []
                for c, x, xe in t['chars']:
                    if c == ' ':
                        if cur:
                            words.append((cur, t['y']))
                        cur = []
                    else:
                        cur.append((c, x, xe))
                if cur:
                    words.append((cur, t['y']))
            ys = sorted({round(y) for _, y in words})
            heads = sorted((ch[0] for ch in sd['chords']), key=lambda h: h.x)
            for vi, yv in enumerate(ys, 1):
                toks = sorted((w for w, y in words if round(y) == yv), key=lambda w: w[0][1])
                # syllables with hyphenation: a '-' token (or trailing '-') links to the next syllable
                syl = []
                for w in toks:
                    txt = "".join(c for c, _, _ in w)
                    if txt.strip('-') == '':
                        if syl:
                            syl[-1]['hy_after'] = True
                        continue
                    hy = txt.endswith('-')
                    syl.append(dict(text=txt.rstrip('-'), x0=w[0][1], cx=(w[0][1] + w[-1][2]) / 2, hy_after=hy))
                if not syl:
                    continue
                if len(syl) > len(heads):
                    log(f"p{pageno} s{si}: {len(syl)} syllables for {len(heads)} notes: {[s_['text'] for s_ in syl]}")
                    continue
                # order-preserving alignment (DP), cost = distance to note (left-aligned or centred)
                def cost(s_, h):
                    return min(abs(s_['x0'] - h.x), abs(s_['cx'] - (h.x + 3))) + (12 if h.tie_stop else 0)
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
                    before = i > 1 and syl[i - 2]['hy_after']
                    after = s_['hy_after']
                    sy = {(False, False): 'single', (False, True): 'begin', (True, True): 'middle', (True, False): 'end'}[(before, after)]
                    h.lyrics[vi] = (s_['text'], sy)
                    if cost(s_, h) > 30:
                        log(f"p{pageno} s{si}: lyric {s_['text']!r} placed {cost(s_, h):.0f}pt from its note")
                    j -= 1
        out.append(sysdata)
    return out, (groups[0] if groups else None)


def build(systems_all, log):
    """Turn parsed systems into per-part measure lists."""
    parts = [[] for _ in range(4)]
    curkey = [0] * 4
    time = None
    for sysdata in systems_all:
        for pi, sd in enumerate(sysdata):
            st = sd['staff']
            bars = sd['bars']
            # measure boundaries: start = after clef/key/time area
            starts = [st.x0] + bars[:-1] if bars else [st.x0]
            ends = bars if bars else [st.x1]
            items = [('c', ch[0].x, ch) for ch in sd['chords']] + [('r', r['x'], r) for r in sd['rests']]
            for mi, (a, b) in enumerate(zip(starts, ends)):
                ts = [t for t in sd['times'] if a - 2 <= t[0] < b]
                if ts:
                    time = (ts[0][1], ts[0][2])
                ev = sorted([it for it in items if a - 1 <= it[1] < b - 1], key=lambda it: it[1])
                if not ev and mi == len(starts) - 1 and mi > 0:
                    continue  # empty space after the last barline (e.g. cautionary key change)
                dyn = [d for d in sd['dyn'] if a - 10 <= d[0] < b - 10]
                words = [w for w in sd.get('words', []) if (a - 10 <= w[0] < b - 10) or (mi == 0 and w[0] < a)]
                kc = [k for x, k in sd['keychanges'] if a - 2 <= x < b - 2]
                if mi == 0:
                    curkey[pi] = st.key
                if kc:
                    curkey[pi] = kc[-1]
                # hairpin end points falling in this measure: (x, hairpin id, 0=start / 1=stop)
                hpp = [(x_, id(hp), k_) for hp in sd['hairpins'] for k_, x_ in enumerate(hp[1:]) if a - 1 <= x_ < b - 1]
                hpk = {id(hp): hp[0] for hp in sd['hairpins']}
                parts[pi].append(dict(hp_points=hpp, hp_kind=hpk, xa=a, xb=b, events=ev, time=time if ts or not parts[pi] else None, key=curkey[pi],
                                      clef=st.clef, dyn=dyn, words=words, meter=time, newsys=(mi == 0),
                                      where=f"p{sd['page']} s{sd['sysno']}"))
    return parts


def to_music21(parts, title, log, group=None):
    from music21 import stream, note, chord, meter, key, clef, tie, dynamics, metadata, duration, pitch, expressions
    names = ['Soprano', 'Contralto', 'Tenor', 'Bass']
    sc = stream.Score()
    sc.metadata = metadata.Metadata(title=title)
    from music21 import spanner
    for pi, ms in enumerate(parts):
        anchors = {}
        p = stream.Part(id=names[pi])
        p.partName = names[pi]
        p.partAbbreviation = names[pi][0]
        prevkey = None
        prevclef = None
        accs = {}
        tied = {}
        for mn, m in enumerate(ms, 1):
            M = stream.Measure(number=mn)
            if m['time']:
                M.append(meter.TimeSignature(f"{m['time'][0]}/{m['time'][1]}"))
            if m['clef'] != prevclef:
                M.append({'treble': clef.TrebleClef(), 'treble8': clef.Treble8vbClef(), 'bass': clef.BassClef()}[m['clef']])
                prevclef = m['clef']
            if m['key'] != prevkey:
                M.append(key.KeySignature(m['key']))
                prevkey = m['key']
            ks = key.KeySignature(m['key'])
            keyalt = {p_.step: p_.alter for p_ in ks.alteredPitches}
            measure_acc = {}
            mlen = F(m['meter'][0] * 4, m['meter'][1])
            xt = []
            total = F(0)
            ev = m['events']
            only_rest = len(ev) == 1 and ev[0][0] == 'r'
            for d in m['dyn']:
                pass
            dyn_list = sorted(m['dyn'])
            words_list = sorted(m['words'])
            for kind, x, obj in ev:
                if kind == 'r':
                    dur = mlen if only_rest else obj['dur']
                    n = note.Rest(quarterLength=dur)
                    if only_rest:
                        n.fullMeasure = True
                else:
                    pitches = []
                    for h in obj:
                        step, octv = note_name(m['clef'], h.steps)
                        k = (step, octv)
                        if h.acc is not None:
                            measure_acc[k] = h.acc
                        alter = measure_acc.get(k, keyalt.get(step, 0))
                        if h.tie_stop and k in tied:
                            alter = tied[k]
                            measure_acc[k] = alter
                        if h.tie_start:
                            tied[k] = alter
                        pitches.append((step, octv, alter, h))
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
                    from music21 import articulations, expressions
                    for a in h.artic:
                        if a == 'accent':
                            n.articulations.append(articulations.Accent())
                        elif a == 'tenuto':
                            n.articulations.append(articulations.Tenuto())
                        elif a == 'breath':
                            n.articulations.append(articulations.BreathMark())
                        elif a == 'falloff':
                            n.articulations.append(articulations.Falloff())
                        elif a == 'fermata':
                            n.expressions.append(expressions.Fermata())
                    for typ, direction in h.beam_types:
                        n.beams.append(typ, direction)
                    for v, (t, sy) in sorted(h.lyrics.items()):
                        n.addLyric(t, lyricNumber=v, applyRaw=True)
                        n.lyrics[-1].syllabic = sy
                while words_list and words_list[0][0] <= x + 8:
                    M.insert(float(total), expressions.TextExpression(words_list.pop(0)[1]))
                while dyn_list and dyn_list[0][0] <= x + 8:
                    M.insert(float(total), dynamics.Dynamic(dyn_list.pop(0)[1]))
                M.insert(float(total), n)
                xt.append((x, total))
                total += F(n.quarterLength).limit_denominator(64)
            # hairpin ends: time offset interpolated from x between event onsets / barlines
            pts = [(m['xa'], F(0))] + [(x_, t_) for x_, t_ in xt] + [(m['xb'], total)]
            for xh, hid, k_ in m['hp_points']:
                lo = max((p_ for p_ in pts if p_[0] <= xh), key=lambda p_: p_[0])
                hi = min((p_ for p_ in pts if p_[0] > xh), key=lambda p_: p_[0], default=(m['xb'], total))
                t = lo[1] + (hi[1] - lo[1]) * F(xh - lo[0]) / F(hi[0] - lo[0]) if hi[0] > lo[0] else lo[1]
                t = F(round(float(t) * 16), 16)  # snap to 64th notes
                anc = spanner.SpannerAnchor()
                M.insert(float(t), anc)
                anchors.setdefault(hid, [m['hp_kind'][hid], None, None])[1 + k_] = anc
            for _, w in words_list:
                M.insert(0, expressions.TextExpression(w))
            if total != mlen:
                log(f"{m['where']} {names[pi]} m{mn}: duration {total} != {mlen}  events={[(k, round(x)) for k, x, _ in ev]}")
            p.append(M)
        for kind_, a1, a2 in anchors.values():
            if a1 is None or a2 is None:
                log(f"{names[pi]}: incomplete {kind_} hairpin")
                continue
            p.insert(0, (dynamics.Crescendo if kind_ == 'crescendo' else dynamics.Diminuendo)(a1, a2))
        sc.append(p)
    if group and len(group['staves']) > 1:
        from music21 import layout
        ps = list(sc.parts)
        sg = layout.StaffGroup([ps[i] for i in group['staves']], symbol=group['symbol'],
                               barTogether=group['barthrough'])
        sc.insert(0, sg)
    return sc


def fix_ties(parts):
    # propagate cross-system/same-pitch tie stops: next note after a tie_start with same steps
    for ms in parts:
        prev = None
        for m in ms:
            for kind, x, obj in m['events']:
                if kind == 'r':
                    prev = None
                    continue
                if prev is not None:
                    for a in prev:
                        if a.tie_start:
                            for h in obj:
                                if h.steps == a.steps:
                                    h.tie_stop = True
                prev = obj


def read_header(page):
    """Title / composer / arranger from the text above the first staff of page 1."""
    mus, texts, _, _ = read_page(page)
    top = min(g.y for g in mus if g.c == STAFF) - 16
    hdr = [t for t in texts if t['y'] < top - 25 and t['text'].strip()]
    info = {}
    if not hdr:
        return info
    title = max(hdr, key=lambda t: t['size'])
    info['title'] = title['text'].strip()
    for t in hdr:
        if t is title:
            continue
        txt = t['text'].strip()
        low = txt.lower()
        if low.startswith(('arr', 'arranjo', 'arrangement')):
            info['arranger'] = txt.split(':', 1)[1].strip() if ':' in txt else txt
        elif t['x0'] > page.rect.width / 2:  # right-aligned credit: composer(s)
            info['composer'] = txt
    return info


def detect(doc):
    """True if the PDF looks like Encore output: a font with many staff-line glyphs ('=')
    together with Sonata noteheads."""
    for page in doc:
        counts = collections.Counter()
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for c in s["chars"]:
                        if c["c"] in (STAFF, 'œ', 'ˆ', '˙'):
                            counts[(s["font"], c["c"] == STAFF)] += 1
        fonts = {f for f, _ in counts}
        if any(counts[(f, True)] >= 10 and counts[(f, False)] >= 1 for f in fonts):
            return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    doc = fitz.open(src)
    p0, p1 = first_page or 1, last_page or len(doc)
    logs = []
    log = logs.append
    allsys = []
    group = None
    for pn in range(p0, p1 + 1):
        sy, grp = parse_page(doc[pn - 1], pn, log)
        allsys += sy
        group = group or grp
    parts = build(allsys, log)
    fix_ties(parts)
    info = read_header(doc[0])
    sc = to_music21(parts, info.get('title', ''), log, group)
    from music21 import metadata
    if 'composer' in info:
        sc.metadata.composer = info['composer']
    if 'arranger' in info:
        sc.metadata.addContributor(metadata.Contributor(role='arranger', name=info['arranger']))
    # visible header (MusicXML <credit>): positions in tenths on an A4 page (1189 x 1682)
    from music21 import text as m21text
    for key_, x, y, just, size in (('title', 595, 1600, 'center', 24), ('arranger', 70, 1530, 'left', 11),
                                   ('composer', 1120, 1530, 'right', 11)):
        if key_ in info:
            tb = m21text.TextBox(('Arr.: ' if key_ == 'arranger' else '') + info[key_], x, y)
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
        for M in p.getElementsByClass('Measure'):
            makeNotation.makeTupletBrackets(M, inPlace=True)
    sc.write('musicxml', fp=dst, makeNotation=False)
    # tag header credits with their role so MuseScore maps them to title/composer/arranger fields
    xml = open(dst, encoding='utf-8').read()
    for key_ in ('title', 'composer', 'arranger'):
        if key_ in info:
            shown = ('Arr.: ' if key_ == 'arranger' else '') + info[key_]
            i = xml.find('>' + shown.replace('&', '&amp;') + '</credit-words>')
            j = xml.rfind('<credit page="1">', 0, i)
            if i > 0 and j >= 0:
                k = j + len('<credit page="1">')
                xml = xml[:k] + f'\n    <credit-type>{key_}</credit-type>' + xml[k:]
    open(dst, 'w', encoding='utf-8').write(xml)
    return logs
