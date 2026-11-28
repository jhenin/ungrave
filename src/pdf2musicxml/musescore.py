"""MuseScore backend: PDFs exported from MuseScore (3/4), music font with standard SMuFL codepoints
(Leland, Bravura, ...).

The PDF is not rasterized. Noteheads, clefs, accidentals, rests, flags, dots, signatures,
articulations and dynamics are glyphs of the music font; their origin is at the staff position.
Staff lines, ledger lines, stems, barlines, lyric hyphens/extenders and hairpins are stroked
lines, beams are filled polygons, and ties/slurs are filled curves (lens shapes).
All tolerances are expressed in staff spaces (`sp`), measured from the staff lines.
"""
import collections
import re
from fractions import Fraction as F

import pymupdf

from . import common
from .common import (Glyph, Beam, near, set_beam_types, apply_tuplet, align_lyrics, read_hairpins,
                     build, fix_ties, to_music21, write_musicxml, page_layout)

# ---------- SMuFL glyph tables ----------
NOTEHEADS = {'': 'breve', '': 'breve', '': 'whole', '': 'half', '': 'black'}
RESTS = {'': F(8), '': F(4), '': F(2), '': F(1), '': F(1, 2),
         '': F(1, 4), '': F(1, 8), '': F(1, 16)}
ACCID = {'': -1, '': 0, '': 1, '': 2, '': -2}
ACC_PAREN = ''  # parentheses around cautionary accidentals
# clef glyph -> (clef name, line of its reference: 1 = bottom line)
CLEFS = {'': 'treble', '': 'treble8', '': 'treble8va', '': 'bass',
         '': 'bass8', '': 'c'}
C_CLEF_BY_LINE = {1: 'soprano', 2: 'mezzo', 3: 'alto', 4: 'tenor', 5: 'baritone'}
TIME_DIGITS = {chr(0xe080 + i): i for i in range(10)}
TIME_SYMBOLS = {'': (4, 4, 'common'), '': (2, 2, 'cut')}
FLAGS = {'': 1, '': 1, '': 2, '': 2, '': 3, '': 3,
         '': 4, '': 4}
DOT = ''
TUPLET_DIGITS = {chr(0xe880 + i): i for i in range(10)}
ARTIC = {'': 'accent', '': 'accent', '': 'staccato', '': 'staccato',
         '': 'tenuto', '': 'tenuto', '': 'staccatissimo', '': 'staccatissimo',
         '': 'marcato', '': 'marcato', '': 'fermata', '': 'fermata',
         '': 'breath', '': 'breath'}
DYN = {'': 'p', '': 'm', '': 'f', '': 'r', '': 's', '': 'z',
       '': 'n', '': 'pppppp', '': 'ppppp', '': 'pppp', '': 'ppp',
       '': 'pp', '': 'mp', '': 'mf', '': 'pf', '': 'ff', '': 'fff',
       '': 'ffff', '': 'fffff', '': 'ffffff', '': 'fp', '': 'fz',
       '': 'sf', '': 'sfp', '': 'sfpp', '': 'sfz', '': 'sfzp',
       '': 'sffz', '': 'rf', '': 'rfz'}
# glyphs that are understood without producing anything
IGNORED = set('') | set(ACC_PAREN)
# metronome-mark note glyphs (text font, e.g. LelandText): -> (type, has_dot)
MET_NOTES = {'': 'breve', '': 'whole', '': 'half', '': 'half',
             '': 'quarter', '': 'quarter', '': 'eighth', '': 'eighth',
             '': '16th', '': '16th'}
MET_DOT = ''


def is_pua(c):
    return '' <= c <= ''


class MStaff(common.Staff):
    def __init__(self, yb, x0, x1, sp):
        super().__init__(yb, x0, x1)
        self.sp = sp
        self.top = yb - 4 * sp

    @property
    def center(self):
        return self.yb - 2 * self.sp

    def dist(self, y):
        """Vertical distance from y to the staff (0 inside)."""
        return max(self.top - y, y - self.yb, 0)


class Arc:
    """A tie or slur: filled lens shape; (xa, ya) and (xb, yb) are its two tips."""

    def __init__(self, d):
        it = d["items"]
        p0, p1 = it[0][1], it[0][-1]
        a, b = (p0, p1) if p0.x <= p1.x else (p1, p0)
        self.xa, self.ya, self.xb, self.yb = a.x, a.y, b.x, b.y
        self.rect = d["rect"]


def read_page(page):
    """Glyphs of the music font, text spans, and the vector shapes of one page."""
    raw = page.get_text("rawdict")
    glyphs, spans = [], []
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if not s["chars"]:
                    continue
                txt = "".join(c["c"] for c in s["chars"])
                spans.append(dict(font=s["font"], size=round(s["size"], 1), text=txt,
                                  x0=s["bbox"][0], x1=s["bbox"][2], y=s["chars"][0]["origin"][1],
                                  flags=s["flags"],
                                  chars=[(c["c"], c["origin"][0], c["bbox"][2]) for c in s["chars"]]))
                for c in s["chars"]:
                    glyphs.append(Glyph(c["c"], c["origin"][0], c["origin"][1], s["size"], s["font"], c["bbox"]))
    musfont = music_font(glyphs)
    mus = [g for g in glyphs if g.font == musfont]
    texts = [s for s in spans if s["font"] != musfont and s["text"].strip()]
    hl, vl, beams, arcs, boxes = [], [], [], [], []
    for d in page.get_drawings():
        kinds = {it[0] for it in d["items"]}
        if d["type"] == 's':
            for it in d["items"]:
                if it[0] == 'l':
                    a, b = it[1], it[2]
                    if abs(a.y - b.y) < 0.01 and abs(a.x - b.x) > 0.01:
                        hl.append((min(a.x, b.x), max(a.x, b.x), a.y, d["width"] or 0))
                    elif abs(a.x - b.x) < 0.01 and abs(a.y - b.y) > 0.01:
                        vl.append((a.x, min(a.y, b.y), max(a.y, b.y), d["width"] or 0))
                elif it[0] in ('re', 'qu'):
                    boxes.append(d["rect"])
        elif 'f' in d["type"] and d.get("fill") == (0.0, 0.0, 0.0):
            if 'c' in kinds:
                arcs.append(Arc(d))
            elif kinds <= {'l', 're', 'qu'}:
                r = d["rect"]
                pts = []
                for it in d["items"]:
                    if it[0] == 'l':
                        pts += [(it[1].x, it[1].y), (it[2].x, it[2].y)]
                    elif it[0] == 're':
                        q = it[1]
                        pts += [(q.x0, q.y0), (q.x1, q.y0), (q.x1, q.y1), (q.x0, q.y1)]
                    else:
                        q = it[1]
                        pts += [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]
                # dedupe consecutive points of the closed polyline
                pp = []
                for p in pts:
                    if not pp or abs(pp[-1][0] - p[0]) > 1e-3 or abs(pp[-1][1] - p[1]) > 1e-3:
                        pp.append(p)
                beams.append(Beam(r, pp))
    return dict(mus=mus, texts=texts, hl=hl, vl=vl, beams=beams, arcs=arcs, boxes=boxes,
                width=page.rect.width, height=page.rect.height)


def music_font(glyphs):
    """The font holding the SMuFL noteheads/clefs."""
    cnt = collections.Counter(g.font for g in glyphs if g.c in NOTEHEADS or g.c in CLEFS)
    if not cnt:
        return None
    return cnt.most_common(1)[0][0]


def find_staves(hl):
    """Staves = 5 equally spaced horizontal lines with the same extent. MuseScore draws staff lines
    in one segment per measure; collinear touching segments are merged first."""
    rows = collections.defaultdict(list)
    for x0, x1, y, w in hl:
        rows[round(y, 1)].append((x0, x1, y))
    lines = []
    for segs in rows.values():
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
                staves.append(MStaff(lines[run[-1]][2], x0, x1, sp))
                break
    staves.sort(key=lambda s: s.yb)
    return staves


def group_systems(staves, vl, mus):
    """Consecutive staves with the same horizontal extent form a system when a vertical line or a
    bracket/brace glyph at their left edge joins them."""
    systems = []
    for st in staves:
        if systems:
            prev = systems[-1][-1]
            same = abs(prev.x0 - st.x0) < 1 and abs(prev.x1 - st.x1) < 1
            joined = any(abs(x - st.x0) < 3 * st.sp and y0 <= prev.yb + 0.5 and y1 >= st.top - 0.5 for x, y0, y1, w in vl) \
                or any(g.c in '' and g.x < st.x0 and g.bbox[1] <= prev.yb and g.bbox[3] >= st.top
                       for g in mus)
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


def parse_page(page, pageno, log, pending=None):
    """Parse one page. Returns (systems, group, info) where each system is a list of per-staff dicts
    (see common.build) and info has the staff labels."""
    P = read_page(page)
    mus, texts, hl, vl, beams, arcs = P['mus'], P['texts'], P['hl'], P['vl'], P['beams'], P['arcs']
    staves = find_staves(hl)
    if not staves:
        return [], None, {}
    systems = group_systems(staves, vl, mus)
    sp = sorted(s.sp for s in staves)[len(staves) // 2]
    u = sp / 4  # scale for tolerances in common (fitted to a 4pt staff space)
    hairpins = read_hairpins(page, u)

    def staff_of(y):
        return min(staves, key=lambda s: (s.dist(y), abs(s.center - y)))

    # glyph sizes: the normal size is the most common notehead size (smaller ones: grace/cue notes)
    hsize = collections.Counter(round(g.size, 1) for g in mus if g.c in NOTEHEADS).most_common(1)
    hsize = hsize[0][0] if hsize else None

    by_staff = collections.defaultdict(list)
    for g in mus:
        by_staff[id(staff_of(g.y))].append(g)

    # stems (thin vertical lines) and barlines (thicker ones spanning a whole staff)
    stem_w = collections.Counter(round(w, 2) for x, y0, y1, w in vl if y1 - y0 < 4.5 * sp).most_common(1)
    stem_w = stem_w[0][0] if stem_w else 0.1 * sp
    stems = [v for v in vl if v[3] <= stem_w + 0.05 and v[2] - v[1] > 1.5 * sp]
    barls = [v for v in vl if v[3] > stem_w + 0.05]

    # ---- text: labels, header/footer, lyrics, expressions ----
    for t in texts:
        t['kind'] = None
    top_staff, bottom_staff = staves[0], staves[-1]
    for t in texts:
        near_st = min(staves, key=lambda s: abs(s.center - t['y']))
        if t['x1'] < near_st.x0 + 0.5 and near_st.top - 2 * sp <= t['y'] <= near_st.yb + 3 * sp:
            t['kind'] = 'label'
            t['label_staff'] = near_st
        elif t['y'] < top_staff.top - 5 * sp:
            t['kind'] = 'header'
        elif t['text'].strip().isdigit() and t['flags'] & 2:
            t['kind'] = 'measure-number'
    # lyrics: text in the band below a staff, in the dominant (font, size) of such bands
    band = {}
    for sys_ in systems:
        for i, st in enumerate(sys_):
            lo = st.yb + 1 * sp
            hi = sys_[i + 1].top if i + 1 < len(sys_) else st.yb + 12 * sp
            band[id(st)] = (lo, hi)
    cand = [t for t in texts if t['kind'] is None and any(lo < t['y'] < hi for lo, hi in band.values())]
    style = collections.Counter((t['font'], t['size']) for t in cand).most_common(1)
    lyr_style = style[0][0] if style else None
    for t in cand:
        if (t['font'], t['size']) == lyr_style and not any(
                b.x0 - 1 <= t['x0'] and t['x1'] <= b.x1 + 1 and b.y0 <= t['y'] <= b.y1 + 1 for b in P['boxes']):
            t['kind'] = 'lyric'
            t['staff'] = next(st for sys_ in systems for st in sys_ if band[id(st)][0] < t['y'] < band[id(st)][1])
    # footer: text below the last staff and its lyrics
    low = max([bottom_staff.yb] + [t['y'] for t in texts if t['kind'] == 'lyric'])
    for t in texts:
        if t['kind'] is None and t['y'] > low + 2 * sp and t['y'] > bottom_staff.yb + 4 * sp:
            t['kind'] = 'footer'
    # metronome marks: note glyph (in the text music font) followed by "= N"
    for t in texts:
        if t['kind'] is None and any(c in MET_NOTES for c in t['text']):
            t['kind'] = 'tempo'
            nt = next(c for c in t['text'] if c in MET_NOTES)
            dots = t['text'].count(MET_DOT)
            rest = [u_ for u_ in texts if u_ is not t and u_['kind'] is None and abs(u_['y'] - t['y']) < 2
                    and -sp <= u_['x0'] - t['x1'] < 3 * sp]
            num = None
            for r in rest:
                m = re.search(r'=\s*(\d+(?:\.\d+)?)', r['text'])
                if m:
                    num = float(m.group(1))
                    num = int(num) if num == int(num) else num
                    r['kind'] = 'tempo-part'
            before = [u_ for u_ in texts if u_ is not t and u_['kind'] is None and abs(u_['y'] - t['y']) < 2
                      and -sp <= t['x0'] - u_['x1'] < 3 * sp]
            label = " ".join(b['text'].strip() for b in before).strip()
            for b in before:
                b['kind'] = 'tempo-part'
            x0 = min([t['x0']] + [b['x0'] for b in before])
            t['tempo'] = (x0, label.rstrip('(').strip(), (MET_NOTES[nt], dots, num))
    for t in texts:
        if t['kind'] is None:
            t['boxed'] = any(b.x0 - 1 <= t['x0'] and t['x1'] <= b.x1 + 1 and b.y0 - 1 <= t['y'] <= b.y1 + 1
                             and b.width < 6 * sp for b in P['boxes'])
    labels = {}
    for t in texts:
        if t['kind'] == 'label':
            labels.setdefault(id(t['label_staff']), []).append(t)

    out = []
    groups = []
    for si, system in enumerate(systems):
        where = f"p{pageno} s{si}"
        # bracket over the staves (MuseScore: thick vertical line, or bracket glyphs)
        brk = [v for v in vl if v[3] > 3 * stem_w and v[0] < system[0].x0 and v[1] <= system[0].yb]
        if brk and len(system) > 1:
            x, y0, y1, w = brk[0]
            cover = [i for i, s_ in enumerate(system) if s_.top >= y0 - sp and s_.yb <= y1 + sp]
            through = all(any(b[1] <= system[i].yb + 0.5 and b[2] >= system[i + 1].top - 0.5 for b in barls)
                          for i in range(len(system) - 1))
            groups.append(dict(symbol='bracket', staves=cover, barthrough=through))
        sysdata = []
        for pi, st in enumerate(system):
            gs = sorted(by_staff[id(st)], key=lambda g: g.x)
            sdata = parse_staff(st, gs, stems, barls, beams, sp, hsize, where, log)
            sdata.update(page=pageno, sysno=si, staff=st, glyphs=gs)
            sysdata.append(sdata)
        # dynamics: glyph runs, belonging to the nearest staff
        for sd in sysdata:
            sd['dyn'] = []
            sd['hairpins'] = []
        dg = sorted((g for st in system for g in by_staff[id(st)] if g.c in DYN), key=lambda g: (round(g.y), g.x))
        runs = []
        for g in dg:
            if runs and abs(runs[-1][-1].y - g.y) < 0.5 and g.x - runs[-1][-1].bbox[2] < 0.5 * sp:
                runs[-1].append(g)
            else:
                runs.append([g])
        for r in runs:
            name = "".join(DYN[g.c] for g in r)
            st = min(system, key=lambda s: s.dist(r[0].y))
            sd = next(d for d in sysdata if d['staff'] is st)
            sd['dyn'].append((r[0].x, name, 'above' if r[0].y < st.center else 'below'))
        for xl, xr, y, kind in hairpins:
            if staff_of(y) not in system:
                continue
            st = min(system, key=lambda s: s.dist(y))
            next(d for d in sysdata if d['staff'] is st)['hairpins'].append(
                (kind, xl, xr, 'above' if y < st.center else 'below'))
        # tuplets: digit glyphs -> beam group containing them, else the nearest run of n notes/rests
        for st, sd in zip(system, sysdata):
            tg = sorted((g for g in sd['glyphs'] if g.c in TUPLET_DIGITS), key=lambda g: g.x)
            nums = []
            for g in tg:
                if nums and abs(nums[-1][-1].y - g.y) < 0.5 and g.x - nums[-1][-1].bbox[2] < 0.3 * sp:
                    nums[-1].append(g)
                else:
                    nums.append([g])
            for num in nums:
                n = int("".join(str(TUPLET_DIGITS[g.c]) for g in num))
                gx = (num[0].x + num[-1].bbox[2]) / 2
                groups_ = collections.defaultdict(list)
                for ch in sd['chords']:
                    if ch[0].beam_rects:
                        groups_[id(ch[0].beam_rects[0])].append(ch)
                hit = [chs for chs in groups_.values() if len(chs) == n
                       and min(c[0].stem[0] for c in chs) - sp <= gx <= max(c[0].stem[0] for c in chs) + sp]
                if hit:
                    apply_tuplet(hit[0], n)
                    continue
                items = sorted([(ch[0].x, 'c', ch) for ch in sd['chords']] + [(r['x'], 'r', r) for r in sd['rests']],
                               key=lambda it: it[0])
                best = None
                for k in range(len(items) - n + 1):
                    win = items[k:k + n]
                    c = (win[0][0] + win[-1][0]) / 2
                    if best is None or abs(c - gx) < abs(best[0] - gx):
                        best = (c, win)
                if best is None or abs(best[0] - gx) > 4 * sp:
                    log(f"{where}: tuplet {n} at x{gx:.0f} without notes")
                    continue
                apply_tuplet([it[2] for it in best[1] if it[1] == 'c'], n)
                normal = 1 << (n.bit_length() - 1)
                for it in best[1]:
                    if it[1] == 'r':
                        it[2]['dur'] *= F(normal, n)
        # ties and slurs
        match_arcs([a for a in arcs if staff_of((a.ya + a.yb) / 2) in system], system, sysdata, sp, where, log)
        # lyrics
        for st, sd in zip(system, sysdata):
            lyrics_for_staff(st, sd, [t for t in texts if t.get('staff') is st], P['hl'], sp, where, log)
        # expressions, rehearsal marks, tempo (texts nearest to this system): to the staff below them
        for sd in sysdata:
            sd['words'] = []
        for t in texts:
            if t['kind'] not in (None, 'tempo') or staff_of(t['y']) not in system:
                continue
            below = [s_ for s_ in system if s_.top > t['y'] - 1.5 * sp]
            st = min(below, key=lambda s_: s_.top) if below else system[-1]
            sd = next(d for d in sysdata if d['staff'] is st)
            if t['kind'] == 'tempo':
                x0, label, extra = t['tempo']
                sd['words'].append((x0, label, 'tempo', extra))
            elif t['boxed']:
                sd['words'].append((t['x0'], t['text'].strip(), 'rehearsal'))
            else:
                sd['words'].append((t['x0'], t['text'].strip()))
            t['kind'] = 'used'
        # staff labels (part names)
        for st, sd in zip(system, sysdata):
            sd['label'] = " ".join(t['text'].strip() for t in sorted(labels.get(id(st), []), key=lambda t: t['y']))
        out.append(sysdata)
    header = [t for t in texts if t['kind'] == 'header']
    return out, (groups[0] if groups else None), dict(header=header, width=P['width'])


def parse_staff(st, gs, stems, barls, beams, sp, hsize, where, log):
    """Clef, signatures, barlines, chords and rests of one staff of one system."""
    # barlines: thick-enough vertical lines covering the whole staff
    bl = [v for v in barls if v[1] <= st.top + 0.2 * sp and v[2] >= st.yb - 0.2 * sp and st.x0 + 0.5 < v[0] <= st.x1 + 0.5]
    cl = []
    for v in sorted(bl):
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
    # clef
    clefg = [g for g in gs if g.c in CLEFS and g.x < st.x0 + 3 * sp]
    if clefg:
        g = clefg[0]
        name = CLEFS[g.c]
        if name == 'c':
            name = C_CLEF_BY_LINE.get(round((st.yb - g.y) / sp) + 1, 'alto')
        st.clef = name
        cx1 = g.bbox[2]
    else:
        st.clef = 'treble'
        cx1 = st.x0
        log(f"{where}: no clef found at the start of a staff; assuming treble")
    for g in gs:
        if g.c in CLEFS and g not in clefg[:1]:
            log(f"{where}: clef change at x{g.x:.0f} not handled")
    # noteheads (normal size only)
    heads = []
    for g in gs:
        if g.c in NOTEHEADS:
            if hsize and g.size < 0.85 * hsize:
                log(f"{where}: small notehead (grace/cue note) at x{g.x:.0f} ignored")
                continue
            heads.append(common.Note(g, NOTEHEADS[g.c], round((st.yb - g.y) / (sp / 2))))
    for h in heads:
        h.w = h.g.bbox[2] - h.g.bbox[0]

    def acc_attached(g):
        return any(abs(h.y - g.y) < 0.3 * sp and 0 < h.x - g.bbox[2] < 1.0 * sp for h in heads)
    # signatures: chains of free accidentals right after the clef, or right after a barline
    accs = sorted((g for g in gs if g.c in ACCID), key=lambda g: g.x)

    def chain_from(x):
        ch = []
        for g in accs:
            if g.x < x - 0.1:
                continue
            ref = ch[-1].bbox[2] if ch else x
            if g.x - ref < (0.6 if ch else 2.0) * sp:
                ch.append(g)
            elif g.x > ref:
                break
        if ch and len(ch) == 1 and acc_attached(ch[0]):
            return []
        if ch and acc_attached(ch[-1]):
            # last one belongs to the first note: keep the chain only if regular before it
            ch = ch[:-1]
        if ch and all(not acc_attached(g) for g in ch):
            # a single natural/sharp/flat with a head at the same y further right could still be a key
            return ch
        return []

    def fifths(ch):
        return sum(1 for g in ch if ACCID[g.c] == 1) - sum(1 for g in ch if ACCID[g.c] == -1)
    keyset = set()
    kc0 = chain_from(cx1)
    st.key = fifths(kc0)
    keyset.update(id(g) for g in kc0)
    keychanges = []
    for bx in bars[:-1]:
        ch = chain_from(bx)
        if ch:
            keychanges.append((bx, fifths(ch)))
            keyset.update(id(g) for g in ch)
    # time signatures: digits at center -/+ 1 sp (several digits side by side), or symbols
    times = []
    tops = [g for g in gs if g.c in TIME_DIGITS and near(g.y, st.center - sp, 0.3 * sp)]
    bots = [g for g in gs if g.c in TIME_DIGITS and near(g.y, st.center + sp, 0.3 * sp)]
    for c in cluster([g.x for g in tops], 1.5 * sp):
        tg = sorted((g for g in tops if c[0] <= g.x <= c[-1]), key=lambda g: g.x)
        bg = sorted((g for g in bots if abs(g.x - c[0]) < 2 * sp), key=lambda g: g.x)
        if bg:
            times.append((min(c[0], bg[0].x), int("".join(str(TIME_DIGITS[g.c]) for g in tg)),
                          int("".join(str(TIME_DIGITS[g.c]) for g in bg))))
    for g in gs:
        if g.c in TIME_SYMBOLS and near(g.y, st.center, 0.5 * sp):
            times.append((g.x,) + TIME_SYMBOLS[g.c])
    # accidentals on notes: nearest free accidental to the left at the same height
    for g in accs:
        if id(g) in keyset:
            continue
        cand = [h for h in heads if abs(h.y - g.y) < 0.3 * sp and 0 < h.x - g.x < 5 * sp]
        if cand:
            h = min(cand, key=lambda h: h.x - g.x)
            if h.acc is None or h.acc_x < g.x:
                h.acc = ACCID[g.c]
                h.acc_x = g.x
        else:
            log(f"{where}: accidental at x{g.x:.0f} not attached to a note")
    # chords: heads sharing a stem; stemless heads (whole notes) by x
    hstem = {}
    for h in heads:
        cands = []
        for v in stems:
            x, y0, y1, w = v
            if y0 - 0.6 * sp <= h.y <= y1 + 0.6 * sp:
                if abs(x - (h.x + h.w)) < 0.6 and y0 < h.y - sp:      # stem up, on the right of the head
                    cands.append((abs(x - (h.x + h.w)), v, -1))
                elif abs(x - h.x) < 0.6 and y1 > h.y + sp:            # stem down, on the left
                    cands.append((abs(x - h.x), v, 1))
                elif abs(x - h.x) < 0.6 and y0 < h.y - sp:            # head on the right of an up stem (second)
                    cands.append((0.5 + abs(x - h.x), v, -1))
                elif abs(x - (h.x + h.w)) < 0.6 and y1 > h.y + sp:    # head on the left of a down stem (second)
                    cands.append((0.5 + abs(x - (h.x + h.w)), v, 1))
        if cands:
            _, v, d = min(cands, key=lambda c: c[0])
            hstem[id(h)] = (v, d)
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
        d = hstem[id(hs[0])][1]
        x, y0, y1, w = v
        stem = (x, y0 if d < 0 else y1, d)
        for h in hs:
            h.stem = stem
        chords.append(hs)
    for c in cluster([h.x for h in loose], 0.5 * sp):
        chords.append(sorted((h for h in loose if c[0] <= h.x <= c[-1]), key=lambda h: h.y))
    chords.sort(key=lambda ch: min(h.x for h in ch))
    # put the leftmost head first (it is the chord position)
    chords = [sorted(ch, key=lambda h: (h.x, h.y)) for ch in chords]
    # rhythm
    for ch in chords:
        h0 = ch[0]
        nbeam = 0
        ch_beams = []
        if h0.stem:
            sx, ye, d = h0.stem
            hy = max(h.y for h in ch) if d < 0 else min(h.y for h in ch)
            ylo, yhi = min(hy, ye) - 0.5 * sp, max(hy, ye) + 0.5 * sp
            for r in beams:
                if r.x0 - 0.5 <= sx <= r.x1 + 0.5 and r.height < 3 * sp:
                    ym = r.ymid_at(min(max(sx, r.x0), r.x1))
                    if ylo <= ym <= yhi and abs(ym - ye) < 3.5 * sp:
                        ch_beams.append(r)
            ch_beams.sort(key=lambda r: -d * r.ymid_at(min(max(sx, r.x0), r.x1)))
            nbeam = len(ch_beams)
            for g in gs:
                if g.c in FLAGS and abs(g.x - sx) < 1 and abs(g.y - ye) < 1.5 * sp:
                    nbeam = max(nbeam, FLAGS[g.c])
        for h in ch:
            h.dots = len([g for g in gs if g.c == DOT and 0 < g.x - (h.x + h.w) < 2.5 * sp
                          and -0.8 * sp <= g.y - h.y <= 0.3 * sp])
        dots = max(h.dots for h in ch)
        dur = common.BASE_DUR[h0.kind] / (2 ** nbeam) * (2 - F(1, 2 ** dots))
        for h in ch:
            h.beams, h.dur, h.chord = nbeam, dur, ch
            h.beam_rects = ch_beams
            h.beam_types = []
    set_beam_types(chords)
    # articulations: glyph horizontally aligned with a chord; breath marks after the preceding chord
    for g in gs:
        if g.c not in ARTIC:
            continue
        a = ARTIC[g.c]
        gx = (g.bbox[0] + g.bbox[2]) / 2
        if a == 'breath':
            prev = [ch for ch in chords if ch[0].x < g.x]
            if prev:
                prev[-1][0].artic.append('breath')
            continue
        cand = [ch for ch in chords if abs(ch[0].x + ch[0].w / 2 - gx) < 1.2 * sp]
        if cand:
            min(cand, key=lambda ch: abs(ch[0].x + ch[0].w / 2 - gx))[0].artic.append(a)
        elif a == 'fermata':
            pass  # fermata over a rest or barline: not handled
    # rests
    rests = []
    for g in gs:
        if g.c in RESTS:
            if hsize and g.size < 0.85 * hsize:
                continue
            dots = len([d for d in gs if d.c == DOT and 0 < d.x - g.bbox[2] < 2 * sp and abs(d.y - g.y) < 1.5 * sp])
            rests.append(dict(x=g.x, y=g.y, dur=RESTS[g.c] * (2 - F(1, 2 ** dots)), glyph=g.c))
    # unknown glyphs
    known = set(NOTEHEADS) | set(RESTS) | set(ACCID) | set(CLEFS) | set(TIME_DIGITS) | set(TIME_SYMBOLS) \
        | set(FLAGS) | {DOT} | set(TUPLET_DIGITS) | set(ARTIC) | set(DYN) | IGNORED
    unknown = collections.Counter(f"U+{ord(g.c):04X}" for g in gs if g.c not in known)
    for c, n in sorted(unknown.items()):
        log(f"{where}: unknown glyph {c} x{n} ignored")
    return dict(bars=bars, barstyles=barstyles, chords=chords, rests=rests, times=times, keychanges=keychanges,
                time_on_change=True)


def match_arcs(arcs, system, sysdata, sp, where, log):
    """Ties connect two consecutive notes of the same pitch; any other arc is a slur. An arc running
    off the end of the system starts a tie/slur continued on the next one; an arc starting before the
    first note ends one from the previous system."""
    for a in arcs:
        ym = (a.ya + a.yb) / 2
        st = min(system, key=lambda s: s.dist(ym))
        sd = next(d for d in sysdata if d['staff'] is st)
        chords = sd['chords']
        if not chords:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} on a staff without notes")
            continue

        def cx(ch):
            return ch[0].x + ch[0].w / 2
        # chord at each end: nearest by x (tips are near the head or its stem)
        L = min(chords, key=lambda ch: abs(cx(ch) - a.xa))
        R = min(chords, key=lambda ch: abs(cx(ch) - a.xb))
        first_x = min(cx(ch) for ch in chords)
        last_x = max(cx(ch) for ch in chords)
        starts_before = a.xa < first_x - 1.5 * sp
        ends_after = a.xb > last_x + 2.5 * sp
        if starts_before and ends_after:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} spans the whole system; ignored")
            continue
        if not starts_before and abs(cx(L) - a.xa) > 3 * sp:
            log(f"{where}: unmatched arc start at x{a.xa:.0f}")
            continue
        if not ends_after and abs(cx(R) - a.xb) > 3 * sp:
            log(f"{where}: unmatched arc end at x{a.xb:.0f}")
            continue
        ordered = sorted(chords, key=cx)
        if starts_before:
            # continuation from the previous system: a tie if R is tied from there (fix_ties), else a slur end
            hR = min(R, key=lambda h: abs(h.y - a.yb))
            hR.slur_stop += 1
            hR.pending_cont = getattr(hR, 'pending_cont', 0) + 1
            continue
        if ends_after:
            hL = min(L, key=lambda h: abs(h.y - a.ya))
            nxt = [ch for ch in ordered if cx(ch) > cx(L) + 0.5]
            if not nxt:
                # last chord: tie or slur into the next system; decided later (see resolve_open_arcs)
                hL.open_arcs = getattr(hL, 'open_arcs', 0) + 1
                continue
            # an arc starting before the last note and running off the system: slur, ended by the
            # continuation arc on the next system
            hL.slur_start += 1
            continue
        if L is R:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} starts and ends on one chord")
            continue
        # tie: R is the chord right after L and shares a pitch near the arc ends
        i = ordered.index(L)
        if i + 1 < len(ordered) and ordered[i + 1] is R:
            same = [(x, y) for x in L for y in R if x.steps == y.steps and not x.tie_start]
            if same:
                x, y = min(same, key=lambda p: abs(p[0].y - a.ya) + abs(p[1].y - a.yb))
                if abs(x.y - a.ya) < 2 * sp:
                    x.tie_start = True
                    y.tie_stop = True
                    continue
        min(L, key=lambda h: abs(h.y - a.ya)).slur_start += 1
        min(R, key=lambda h: abs(h.y - a.yb)).slur_stop += 1


def resolve_open_arcs(parts):
    """Arcs crossing a system break: the last notes of system N count their `open_arcs`, and the notes
    of system N+1 reached by a continuation arc count `pending_cont`. An open arc to a note of the same
    pitch on the next chord, which a continuation reaches, is a tie (at most one per note); any other
    is a slur (its stop was already counted on the continuation's note)."""
    for ms in parts:
        evs = [obj for m in ms for kind, x, obj in m['events'] if kind == 'c']
        for i, ch in enumerate(evs):
            for h in ch:
                for _ in range(getattr(h, 'open_arcs', 0)):
                    nxt = evs[i + 1] if i + 1 < len(evs) else []
                    same = [y for y in nxt if y.steps == h.steps and getattr(y, 'pending_cont', 0)]
                    if same and not h.tie_start:
                        h.tie_start = True
                        same[0].tie_stop = True
                        same[0].slur_stop -= 1
                        same[0].pending_cont -= 1
                    else:
                        h.slur_start += 1


def lyrics_for_staff(st, sd, lt, hl, sp, where, log):
    """Syllables of each lyric line under this staff, aligned with the notes in order. Hyphens are short
    horizontal lines between syllables (a trailing '-' in the text also counts)."""
    rows = collections.defaultdict(list)
    for t in lt:
        key = next((k for k in rows if abs(k - t['y']) < 1.5), t['y'])
        rows[key].append(t)
    heads = sorted((ch[0] for ch in sd['chords']), key=lambda h: h.x)
    for vi, yv in enumerate(sorted(rows), 1):
        toks = sorted(rows[yv], key=lambda t: t['x0'])
        size = toks[0]['size']
        hy = [(x0, x1) for x0, x1, y, w in hl if x1 - x0 < 1.5 * sp and yv - 0.7 * size < y < yv - 0.05 * size]
        # PyMuPDF may put several syllables in one span: split at spaces and at gaps between characters
        words = []
        for t in toks:
            cur, prev_x1 = [], None
            for c, x, xe in t['chars']:
                if c == ' ' or (prev_x1 is not None and x - prev_x1 > 0.04 * size):
                    if cur:
                        words.append(cur)
                    cur = []
                if c != ' ':
                    cur.append((c, x, xe))
                prev_x1 = xe
            if cur:
                words.append(cur)
        syl = []
        for w in words:
            # the text is kept as printed (a '-' typed in a syllable is part of it); hyphens drawn
            # by MuseScore between syllables are lines
            txt = "".join(c for c, _, _ in w)
            syl.append(dict(text=txt, x0=w[0][1], x1=w[-1][2], cx=(w[0][1] + w[-1][2]) / 2,
                            hy_after=False, v=vi))
        if not syl:
            continue
        for x0, x1 in hy:
            prev = [s for s in syl if s['x1'] <= x0 + 0.5]
            if prev:
                max(prev, key=lambda s: s['x1'])['hy_after'] = True
            elif x1 <= syl[0]['x0'] + 0.5:
                syl[0]['hy_before'] = True

        def cost(s_, h):
            return min(abs(s_['x0'] - h.x), abs(s_['cx'] - (h.x + h.w / 2))) + (3 * sp if h.tie_stop else 0)
        if not align_lyrics(syl, heads, cost, log, where):
            log(f"{where}: {len(syl)} syllables for {len(heads)} notes: {[s_['text'] for s_ in syl]}")


def link_hyphens(parts):
    """A syllable ending a system with a hyphen continues on the next system: make the next syllable of
    the same verse a 'middle'/'end' one."""
    for ms in parts:
        last = {}
        for m in ms:
            for kind, x, obj in m['events']:
                if kind != 'c':
                    continue
                h = obj[0]
                for v, (t, sy) in list(h.lyrics.items()):
                    p = last.get(v)
                    if p is not None and p[1] in ('begin', 'middle') and sy in ('single', 'begin'):
                        h.lyrics[v] = (t, {'single': 'end', 'begin': 'middle'}[sy])
                    elif p is not None and p[1] in ('single', 'end') and sy in ('middle', 'end'):
                        h.lyrics[v] = (t, {'middle': 'begin', 'end': 'single'}[sy])
                    last[v] = h.lyrics[v]


def read_header(first_page_info, width):
    """Title (largest text, several lines joined), subtitle (other centred text), composer (right
    column), lyricist (left column) from the text above the first system of page 1."""
    hdr = sorted(first_page_info, key=lambda t: t['y'])
    info = {}
    if not hdr:
        return info
    big = max(t['size'] for t in hdr)
    title = [t for t in hdr if t['size'] == big]
    info['title'] = "\n".join(t['text'].strip() for t in title)
    rest = [t for t in hdr if t['size'] != big]
    centred = [t for t in rest if abs((t['x0'] + t['x1']) / 2 - width / 2) < width * 0.1]
    if centred:
        info['subtitle'] = "\n".join(t['text'].strip() for t in centred)
    right = [t for t in rest if t not in centred and t['x1'] > width * 0.6]
    leftcol = [t for t in rest if t not in centred and t['x0'] < width * 0.4]
    if right:
        block = [right[0]]
        for t in right[1:]:
            if t['y'] - block[-1]['y'] <= 1.3 * block[-1]['size']:
                block.append(t)
            else:
                break
        info['composer'] = "\n".join(t['text'].strip() for t in block)
    arr = [t for t in rest if t['text'].strip().lower().startswith(('arr', 'arranged', 'arrangement'))]
    if arr:
        txt = arr[0]['text'].strip()
        info['arranger'] = txt.split(':', 1)[1].strip() if ':' in txt else txt
        leftcol = [t for t in leftcol if t is not arr[0]]
        if info.get('composer', '').startswith(txt):
            del info['composer']
    if leftcol:
        info['lyricist'] = "\n".join(t['text'].strip() for t in leftcol)
    return info


def detect(doc):
    """True if the PDF was made by MuseScore (producer/creator metadata), or if it has a music font
    with SMuFL noteheads and clefs and its staff lines are vector lines."""
    meta = doc.metadata or {}
    if 'musescore' in (meta.get('creator') or '').lower() or 'musescore' in (meta.get('producer') or '').lower():
        return True
    for page in list(doc)[:2]:
        cnt = collections.Counter()
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for c in s["chars"]:
                        if c["c"] in NOTEHEADS or c["c"] in CLEFS:
                            cnt[s["font"]] += 1
        if cnt and cnt.most_common(1)[0][1] >= 5:
            return True
    return False


def assign_parts(allsys, log):
    """Part index of each staff: by staff label when systems have different numbers of staves
    (hidden empty staves), else by position. Returns (names, abbreviations)."""
    n = max(len(s) for s in allsys)
    full = next(s for s in allsys if len(s) == n)
    names = [sd['label'] or f"Part {i + 1}" for i, sd in enumerate(full)]
    abbrevs = [None] * n
    for sysdata in allsys:
        if len(sysdata) == n:
            for i, sd in enumerate(sysdata):
                sd['part'] = i
                if sd is not full[i] and sd['label'] and sd['label'] != names[i] and abbrevs[i] is None:
                    abbrevs[i] = sd['label']
    for sysdata in allsys:
        if len(sysdata) == n:
            continue
        ok = True
        for sd in sysdata:
            i = next((k for k in range(n) if sd['label'] and sd['label'] in (names[k], abbrevs[k])), None)
            if i is None:
                ok = False
                break
            sd['part'] = i
        if not ok:
            log(f"p{sysdata[0]['page']} s{sysdata[0]['sysno']}: {len(sysdata)} staves instead of {n} "
                f"and the staff labels don't identify the parts; staves taken from the top")
            for i, sd in enumerate(sysdata):
                sd['part'] = i
    abbrevs = [a or nm for a, nm in zip(abbrevs, names)]
    return names, abbrevs


def fill_hidden(allsys, nparts):
    """Systems where some staves are hidden (empty): give the missing parts whole-measure rests,
    with the barlines of a visible staff."""
    prev = {}
    for sysdata in allsys:
        have = {sd['part'] for sd in sysdata}
        for sd in sysdata:
            prev[sd['part']] = sd['staff']
        ref = sysdata[0]
        for p in range(nparts):
            if p in have:
                continue
            old = prev.get(p)
            st = MStaff(ref['staff'].yb, ref['staff'].x0, ref['staff'].x1, ref['staff'].sp)
            st.clef = old.clef if old else 'treble'
            st.key = ref['staff'].key
            starts = [st.x0] + ref['bars'][:-1]
            rests = [dict(x=a + 0.5, y=0, dur=F(0), glyph='hidden') for a in starts]
            sysdata.append(dict(ref, part=p, staff=st, chords=[], rests=rests, dyn=[], hairpins=[], words=[],
                                label=''))
        sysdata.sort(key=lambda sd: sd['part'])


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings.
    The whole score is always read (time signature, part names and ties come from earlier pages);
    only the measures of the requested pages are written."""
    doc = pymupdf.open(src)
    p0, p1 = first_page or 1, last_page or len(doc)
    logs = []
    allsys = []
    group = None
    header = []
    for pn in range(1, len(doc) + 1):
        sy, grp, inf = parse_page(doc[pn - 1], pn, logs.append if p0 <= pn <= p1 else (lambda *_: None))
        allsys += sy
        if p0 <= pn <= p1:
            group = group or grp
        if pn == 1:
            header = inf.get('header', [])
    if not allsys:
        raise ValueError(f"{src}: no staves found")
    names, abbrevs = assign_parts(allsys, logs.append)
    fill_hidden(allsys, len(names))
    parts = build(allsys, logs.append, nparts=len(names))
    fix_ties(parts)
    resolve_open_arcs(parts)
    link_hyphens(parts)
    if (p0, p1) != (1, len(doc)):
        for ms in parts:
            ms[:] = [m for m in ms if p0 <= m['page'] <= p1]
            if ms and not ms[0]['time']:
                ms[0]['time'] = ms[0]['meter']
    info = read_header(header, doc[0].rect.width)
    sc = to_music21(parts, info.get('title', ''), logs.append, group, names=names, abbrevs=abbrevs, slurs=True)
    sps = sorted(sd['staff'].sp for sy in allsys for sd in sy)
    write_musicxml(sc, dst, info, logs.append, page=page_layout(doc[0], sps[len(sps) // 2]))
    return logs
