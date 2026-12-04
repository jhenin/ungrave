"""Encore backend: PDFs exported from Encore (embedded music font with the Sonata character mapping).

Unlike the `vector` backends, Encore draws almost everything with font glyphs: staff lines are '='
segments (origin on the bottom line), stems are stacked segment glyphs, barlines are 'l' segments
repeated down the system, and up- and down-stem noteheads are different glyphs. Beams are filled
paths, ties and slurs doubled stroked curves. Staves, stems and arcs are therefore read here; staff
labels, hidden staves, measure assembly and output are shared (`vector.assign_parts`/`fill_hidden`,
`common`). Tolerances are in units of u = staff space / 4 (1 on a 16pt staff).
"""
import collections
from fractions import Fraction as F
import pymupdf as fitz

from . import common, vector
from .common import (Glyph, Beam, Staff, near, set_beam_types, apply_tuplet, align_lyrics,
                     read_hairpins, build, fix_ties, to_music21, write_musicxml, page_layout)

# ---------- glyph tables (Sonata mapping) ----------
NOTEHEADS = {'œ': 'black', 'ˆ': 'black', '˙': 'half', 'w': 'whole'}
RESTS = {'Ó': F(2), 'Œ': F(1), '‰': F(1, 2), '≈': F(1, 4), '®': F(1, 8), '∑': F(4), 'î': F(4)}
ACCID = {'b': -1, 'n': 0, '#': 1, 'º': -2, 'Ü': 2}
TUPLET = {'£': 3, '∞': 5, '§': 6, '¶': 7}
ARTIC = {'>': 'accent', '_': 'tenuto', 'U': 'fermata', 'u': 'fermata-below', ',': 'breath'}
DYN = {'S': 'sf', 'π': 'pp', 'p': 'p', 'P': 'mp', 'F': 'mf', 'f': 'f', 'ƒ': 'ff', 'Ï': 'fff', '∏': 'ppp'}
FLAGS = {'j': 1, 'J': 1, 'k': 2, 'K': 2}  # eighth / sixteenth flags (lowercase: stem up)
CLEFS = {'&': 'treble', '?': 'bass'}
CLEF8 = '•'      # small '8' under a clef: octave clef
STEM = '»«'
STAFF = '='
BAR = 'l'
BRACKET = '[“¬L'  # pieces of the system bracket
# understood without producing anything: final barline piece, wavy line (read with the chords), spaces
KNOWN = (set(NOTEHEADS) | set(RESTS) | set(ACCID) | set(TUPLET) | set(ARTIC) | set(DYN) | set(FLAGS)
         | set(CLEFS) | set(CLEF8) | set(STEM) | {STAFF, BAR, '.', 'g', '”', ' '} | set(BRACKET) | set('0123456789'))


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
    u = staff_space(mus) / 4
    beams, curves = [], []
    draws = page.get_drawings()
    boxes = [d["rect"] for d in draws if d["type"] == 's' and {it[0] for it in d["items"]} == {'re'} and d["rect"].width > 20 * u]
    for t in texts:
        t['boxed'] = any(b.x0 - u <= t['x0'] and t['x1'] <= b.x1 + u and b.y0 <= t['y'] <= b.y1 + u for b in boxes)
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
        elif kinds == {'re'} and 1.5 * u < r.height < 3.5 * u and r.width > 3 * u and not any(
                abs(c.x0 - r.x0) < 1.5 * u and abs(c.x1 - r.x1) < 1.5 * u and abs(c.y1 - r.y1) < 1.5 * u for c in curves):
            # horizontal beam drawn as a rectangle (tie bodies are also filled rects, but coincide with a curve)
            beams.append(Beam(r, [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]))
    return mus, texts, beams, curves


def staff_space(mus):
    """Staff space: the staff-line glyph is one staff high (4 spaces) at its font size. The size carries
    a little rounding (15.955 for a 16pt staff whose notes are exactly 2pt apart): round to 1/8 pt."""
    sizes = sorted(g.size for g in mus if g.c == STAFF)
    return round(sizes[len(sizes) // 2] / 4 * 8) / 8 if sizes else 4.0


def make_note(g, staff):
    return common.Note(g, NOTEHEADS[g.c], round((staff.yb - g.y) / (staff.sp / 2)))


def find_staves(mus, sp):
    """Staves from the staff-line glyphs (one row per staff), grouped into systems: consecutive staves
    joined by barline glyphs in the gap between them."""
    rows = collections.defaultdict(list)
    for g in mus:
        if g.c == STAFF:
            rows[round(g.y * 2) / 2].append(g)
    staves = []
    for y, gs in sorted(rows.items()):
        st = Staff(y, min(g.x for g in gs), max(g.bbox[2] for g in gs))
        st.sp, st.top = sp, y - 4 * sp
        staves.append(st)
    systems = []
    for st in staves:
        prev = systems[-1][-1] if systems else None
        if prev and any(g.c == BAR and prev.yb < g.y <= st.top + 0.1 * sp for g in mus):
            systems[-1].append(st)
        else:
            systems.append([st])
    return staves, systems


def parse_page(page, pageno, log):
    mus, texts, beams, curves = read_page(page)
    sp = staff_space(mus)
    u = sp / 4  # tolerances below were fitted to a 16pt staff (u = 1)
    hairpins = read_hairpins(page, u)
    staves, systems = find_staves(mus, sp)

    def staff_of(y):
        return min(staves, key=lambda s: abs(s.center - y))

    by_staff = collections.defaultdict(list)
    for g in mus:
        if g.c == STAFF:
            continue
        if g.c == CLEF8 and any(s_.yb < g.y for s_ in staves):
            # the octave '8' under a clef belongs to the staff above it
            by_staff[id(max((s_ for s_ in staves if s_.yb < g.y), key=lambda s_: s_.yb))].append(g)
            continue
        by_staff[id(staff_of(g.y))].append(g)

    def sysbars(system, cx):
        xs = sorted(g.x for g in mus if g.c == BAR and system[0].yb - 20 * u <= g.y <= system[-1].yb + 2 * u and g.x > cx)
        cl = []
        for x in xs:
            if cl and x - cl[-1][-1] < 3 * u:
                cl[-1].append(x)
            else:
                cl.append([x])
        return [c[-1] for c in cl]
    # classify text spans: staff labels, lyrics (line just below a staff), measure numbers, expressions
    labels = {}
    for t in texts:
        st = min(staves, key=lambda s_: abs(s_.center - t['y']))
        if t['x1'] < st.x0 and st.top - 2 * sp <= t['y'] <= st.yb + 3 * sp and not t['text'].strip().isdigit():
            labels.setdefault(id(st), []).append(t)
            t['label'] = True
    for t in texts:
        if t.get('label') or t["text"].strip().isdigit():
            continue
        if 9 * u <= t["size"] <= 11 * u and not t['boxed']:
            st = max((s_ for s_ in staves if s_.yb + 4 * u < t["y"] < s_.yb + 40 * u), key=lambda s_: s_.yb, default=None)
            if st is not None:
                t['staff'] = st
                continue
        system = next((sy for sy in systems if sy[0].yb - 50 * u < t["y"] < sy[-1].yb + 40 * u), None)
        if system:
            t['expr_staff'] = min((s_ for s_ in system if s_.top > t["y"] - 6 * u), key=lambda s_: s_.yb,
                                  default=system[-1])
    out = []
    for si, system in enumerate(systems):
        where = f"p{pageno} s{si + 1}"
        sysdata = []
        # bracket: '[' glyph segments at the left edge; which staves do they cover?
        br = [g for g in mus if g.c == '[' and system[0].yb - 20 * u <= g.y <= system[-1].yb + 2 * u]
        groups = []
        if br:
            ylo, yhi = min(g.y for g in br) - 4 * sp, max(g.y for g in br)
            cover = [i for i, s_ in enumerate(system) if s_.top >= ylo - 2 * u and s_.yb <= yhi + 2 * u]
            # barlines drawn through the gaps between staves?
            bx = min(g.x for g in br)
            through = all(any(system[i].yb < g.y - 8 * u < system[i + 1].top and g.x > bx + 8 * u
                              for g in mus if g.c == BAR) for i in range(len(system) - 1))
            groups.append(dict(symbol='bracket', staves=cover, barthrough=through))
        for pi, st in enumerate(system):
            gs = sorted(by_staff[id(st)], key=lambda g: g.x)
            clefg = [g for g in gs if g.c in CLEFS and near(g.y, st.yb, u)]
            cx = clefg[0].x if clefg else st.x0
            st.clef = CLEFS[clefg[0].c] if clefg else 'treble'
            if clefg and any(g.c == CLEF8 and abs(g.x - clefg[0].x) < 3 * sp and g.y > st.yb for g in gs):
                st.clef += '8'
            if not clefg:
                log(f"{where}: no clef found at the start of a staff; assuming treble")
            bars = sysbars(system, cx)
            if not bars or bars[-1] < st.x1 - 20 * u:
                bars.append(st.x1)  # closing barline drawn with another glyph (e.g. final double bar)
            # the final barline: '”' segments (its thick line) down the system at the staff's end
            barstyles = {bars[-1]: 'final'} if any(
                g.c == '”' and abs(g.x - bars[-1]) < 8 * u and system[0].yb - 20 * u <= g.y <= system[-1].yb + 2 * u
                for g in mus) else {}
            heads = [make_note(g, st) for g in gs if g.c in NOTEHEADS]
            first_head = min([h.x for h in heads] + [st.x1])
            # key signature: accidentals right after the clef, before time sig / first note
            keyacc = [g for g in gs if g.c in 'b#' and cx + 8 * u < g.x < cx + 40 * u and g.x < first_head - 8 * u
                      and not any(near(g.y, h.y, 1.5 * u) and 0 < h.x - g.x < 10 * u for h in heads)]
            st.key = -len([g for g in keyacc if g.c == 'b']) + len([g for g in keyacc if g.c == '#'])
            keyset = {id(g) for g in keyacc}
            # time signatures: digits stacked on the 2nd and 4th lines from the bottom
            tops = [g for g in gs if g.c.isdigit() and near(g.y, st.yb - 3 * sp, u)]
            bots = [g for g in gs if g.c.isdigit() and near(g.y, st.yb - sp, u)]
            times = []
            for t in tops:
                b = [g for g in bots if near(g.x, t.x, 2 * u)]
                if b:
                    times.append((t.x, int(t.c), int(b[0].c)))
            stems = [g for g in gs if g.c in STEM]
            used_acc = set(keyset)
            for h in heads:
                # accidental
                for g in gs:
                    if g.c in ACCID and id(g) not in keyset and near(g.y, h.y, 1.2 * u) and 0 < h.x - g.x < 11 * u:
                        h.acc = ACCID[g.c]
                        used_acc.add(id(g))
                # dots
                h.dots = len([g for g in gs if g.c == '.' and 4 * u < g.x - h.x < 14 * u and -3.5 * u <= g.y - h.y <= 1.5 * u])
            # mid-system key changes: free-standing accidentals right after a barline
            keychanges = []
            for bx in bars:
                ks_ = [g for g in gs if g.c in 'b#n' and id(g) not in used_acc and bx < g.x < bx + 45 * u
                       and not any(near(g.y, h.y, 1.2 * u) and 0 < h.x - g.x < 11 * u for h in heads)]
                if ks_:
                    keychanges.append((bx, len([g for g in ks_ if g.c == '#']) - len([g for g in ks_ if g.c == 'b'])))
            # chords: same x heads
            heads.sort(key=lambda h: (h.x, h.y))
            chords = []
            for h in heads:
                if chords and near(chords[-1][0].x, h.x, 1.5 * u):
                    chords[-1].append(h)
                else:
                    chords.append([h])
            # rhythm
            for ch in chords:
                h0 = ch[0]
                # stem: '«' segments = stem up (drawn from the notehead origin; the stem sits at its right edge),
                #       '»' segments = stem down
                ytop, ybot = min(h.y for h in ch), max(h.y for h in ch)
                ss = [g for g in stems if near(g.x, h0.x, 0.8 * u) and ytop - 45 * u < g.y < ybot + 45 * u]
                up = [g for g in ss if g.c == '«']
                down = [g for g in ss if g.c == '»']
                st_ = None
                if up and len(up) >= len(down):
                    st_ = (h0.x + 5.3 * u, min(g.y for g in up) - sp, -1)
                elif down:
                    st_ = (h0.x, max(g.y for g in down) + sp, 1)
                for h in ch:
                    h.stem = st_
                kind = h0.kind
                nbeam = 0
                ch_beams = []
                if st_:
                    sx, ye, d = st_
                    for r in beams:
                        if r.x0 - 1.5 * u <= sx <= r.x1 + 1.5 * u and r.y0 - 12 * u <= ye <= r.y1 + 12 * u and r.height < 14 * u:
                            nbeam += 1
                            ch_beams.append(r)
                    # primary beam is the one at the stem tip: lowest for stems down, highest for stems up
                    ch_beams.sort(key=lambda r: -d * r.ymid_at(min(max(sx, r.x0), r.x1)))
                    ylo, yhi = min(h0.y, ye) - 6 * u, max(h0.y, ye) + 6 * u
                    for g in gs:
                        if g.c in FLAGS and (near(g.x, h0.x, u) or near(g.x, sx, 2 * u)) and ylo <= g.y <= yhi:
                            nbeam = max(nbeam, FLAGS[g.c])
                base = common.BASE_DUR[kind] / (2 ** nbeam)
                dots = max(h.dots for h in ch)
                dur = base * (2 - F(1, 2 ** dots))
                for h in ch:
                    h.beams, h.dur, h.chord = nbeam, dur, ch
                    h.beam_rects = ch_beams
                    h.beam_types = []
            set_beam_types(chords)
            # articulations: glyph horizontally aligned with a chord (breath mark: after the preceding chord)
            for g in gs:
                if g.c not in ARTIC:
                    continue
                if ARTIC[g.c] == 'breath':
                    if any(t.c in TUPLET and abs(t.x - g.x) < 15 * u and abs(t.y - g.y) < 25 * u for t in mus):
                        continue  # part of a tuplet marking
                    prev = [ch for ch in chords if ch[0].x < g.x]
                    if prev:
                        max(prev, key=lambda ch: ch[0].x)[0].artic.append('breath')
                    continue
                cand = [ch for ch in chords if abs(ch[0].x - g.x) < 4 * u]
                if not cand and ARTIC[g.c].startswith('fermata'):
                    # fermata at the end of a line (e.g. after a glissando): goes to the preceding chord
                    cand = [ch for ch in chords if ch[0].x < g.x][-1:]
                if cand:
                    min(cand, key=lambda ch: abs(ch[0].x - g.x))[0].artic.append(ARTIC[g.c])
            # wavy line ('g' segments) starting right after a chord: fall-off glissando
            for ch in chords:
                if any(g.c == 'g' and 8 * u < g.x - ch[0].x < 22 * u for g in gs):
                    ch[0].artic.append('falloff')
            # rests
            rests = []
            for g in gs:
                if g.c in RESTS:
                    dots = len([d for d in gs if d.c == '.' and 3 * u < d.x - g.x < 14 * u and abs(d.y - g.y) < 6 * u])
                    rests.append(dict(x=g.x, y=g.y, dur=RESTS[g.c] * (2 - F(1, 2 ** dots)), glyph=g.c))
            # dynamics (placed between staves; attach to staff above-or-own)
            dyns = [(g.x, DYN[g.c], g.y) for g in gs if g.c in DYN and (g.y > st.yb + 2 * u or g.y < st.yb - 20 * u)]
            unknown = collections.Counter(g.c for g in gs if g.c not in KNOWN)
            for c, n in sorted(unknown.items()):
                log(f"{where}: unknown glyph {c!r} (U+{ord(c):04X}) x{n} not read")
            sysdata.append(dict(keychanges=keychanges, page=pageno, sysno=si + 1, staff=st, bars=bars, barstyles=barstyles,
                                chords=chords,
                                rests=rests, times=times, dyn=dyns, glyphs=gs,
                                label=" ".join(t['text'].strip() for t in sorted(labels.get(id(st), []), key=lambda t: t['y']))))
        sysdata[0]['groups'] = groups
        # dynamics above a staff belong to that staff; reassign those below staff i (between staves) to staff i+1
        for i, sd in enumerate(sysdata):
            st = sd['staff']
            keep = []
            for x, dname, gy in sd['dyn']:
                if gy > st.yb and i + 1 < len(sysdata):
                    sysdata[i + 1].setdefault('dyn2', []).append((x, dname, gy))
                else:
                    keep.append((x, dname, gy))
            sd['dyn'] = keep
        for sd in sysdata:
            # placement relative to the staff the dynamic now belongs to
            sd['dyn'] = [(x, dname, 'above' if gy < sd['staff'].center else 'below')
                         for x, dname, gy in sd['dyn'] + sd.get('dyn2', [])]
            sd['hairpins'] = []
        # hairpins: like dynamics, a hairpin printed between two staves belongs to the staff below it
        for xl, xr, y, kind in hairpins:
            if staff_of(y) not in system:
                continue
            sd = next((d for d in sysdata if d['staff'].top > y - 2 * u), sysdata[-1])
            sd['hairpins'].append((kind, xl, xr, 'above' if y < sd['staff'].center else 'below'))
        # tuplets: numeral glyph -> nearest beam group containing it horizontally
        for g in mus:
            if g.c not in TUPLET or staff_of(g.y) not in system:
                continue
            best = None
            for sd in sysdata:
                bgroups = collections.defaultdict(list)
                for ch in sd['chords']:
                    if ch[0].beam_rects:
                        bgroups[id(ch[0].beam_rects[0])].append(ch)
                for chs in bgroups.values():
                    xs = [c[0].stem[0] for c in chs]
                    if min(xs) - 4 * u <= g.x <= max(xs) + 4 * u and len(chs) > 1:
                        r = chs[0][0].beam_rects[0]
                        dist = abs(r.ymid_at(min(max(g.x, r.x0), r.x1)) - g.y)
                        if best is None or dist < best[0]:
                            best = (dist, chs)
            if best is None:
                log(f"{where}: tuplet {TUPLET[g.c]} at x{g.x:.0f} without beam group")
                continue
            apply_tuplet(best[1], TUPLET[g.c])
        # ties / slurs: Encore draws each arc as two halves, each stroked twice; union overlapping/touching pieces
        cv = sorted((r for r in curves if staff_of((r.y0 + r.y1) / 2) in system), key=lambda r: r.x0)
        arcs = []
        for r in cv:
            m = next((a for a in arcs if r.x0 <= a[1] + 2 * u and r.x1 >= a[0] - 2 * u and near(a[3], r.y1, 1.5 * u)), None)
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
            left = [h for h in heads if -4 * u <= x0 - h.x <= 12 * u and abs(h.y - y1) < 14 * u]
            lx = min((h.x for h in left), default=-1)
            right = [h for h in heads if -12 * u <= h.x - x1 <= 4 * u and abs(h.y - y1) < 14 * u and h.x > lx + 3 * u]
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
            elif left and not any(h.x > max(l_.x for l_ in left) + 3 * u for h in heads):
                l = min(left, key=lambda h: abs(h.y - ya))
                l.tie_start = True  # continues to next system
            elif right:
                pass  # continuation from previous system; handled by tie_start of previous note
            else:
                log(f"{where}: unmatched arc {x0:.0f}-{x1:.0f} y{y1:.0f}")
        # lyrics & text (classification done page-wide before the system loop)
        sys_texts = [t for t in texts if t.get('staff') in system]
        for sd in sysdata:
            ex = sorted((t for t in texts if t.get('expr_staff') is sd['staff']), key=lambda t: t['y'])
            merged = []
            for t in ex:
                if merged and abs(merged[-1]['x0'] - t['x0']) < 3 * u and t['y'] - merged[-1]['y'] < 14 * u:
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
                for s_ in syl:
                    s_['v'] = vi

                def cost(s_, h):
                    return min(abs(s_['x0'] - h.x), abs(s_['cx'] - (h.x + 3 * u))) + (12 * u if h.tie_stop else 0)
                if not align_lyrics(syl, heads, cost, log, where):
                    log(f"{where}: {len(syl)} syllables for {len(heads)} notes: {[s_['text'] for s_ in syl]}")
        out.append(sysdata)
    return out


def read_header(page):
    """Title / composer / arranger from the text above the first staff of page 1."""
    mus, texts, _, _ = read_page(page)
    sp = staff_space(mus)
    top = min(g.y for g in mus if g.c == STAFF) - 4 * sp
    hdr = [t for t in texts if t['y'] < top - 6.25 * sp and t['text'].strip()]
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
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings.
    The whole score is always read (time signature, part names and ties come from earlier pages);
    only the measures of the requested pages are written."""
    doc = fitz.open(src)
    p0, p1 = first_page or 1, last_page or len(doc)
    logs = common.Log()
    allsys = []
    for pn in range(1, len(doc) + 1):
        allsys += parse_page(doc[pn - 1], pn, logs.append if p0 <= pn <= p1 else (lambda *_: None))
    if not allsys:
        raise common.UnsupportedPDF(f"{src}: no staves found")
    names, abbrevs = vector.assign_parts(allsys, logs.append)
    vector.fill_hidden(allsys, len(names))
    groups = vector.part_groups(allsys, len(names))
    parts = build(allsys, logs.append, nparts=len(names))
    fix_ties(parts)
    if (p0, p1) != (1, len(doc)):
        for ms in parts:
            ms[:] = [m for m in ms if p0 <= m['page'] <= p1]
            if ms and not ms[0]['time']:
                ms[0]['time'] = ms[0]['meter']
    info = read_header(doc[0])
    sc = to_music21(parts, info.get('title', ''), logs.append, names=names, abbrevs=abbrevs, groups=groups)
    logs.geometry = common.geometry(allsys, parts, names)
    sps = sorted(sd['staff'].sp for sy in allsys for sd in sy)
    write_musicxml(sc, dst, info, logs.append, page=page_layout(doc[allsys[0][0]['page'] - 1], sps[len(sps) // 2]))
    return logs
