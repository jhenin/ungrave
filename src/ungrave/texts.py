"""The texts of a page: header, lyrics, figured bass, ending numbers."""
import collections
import re
import unicodedata

from .common import align_lyrics
from .jumps import CODA_WORD
from .layout import cluster
from .model import Rest, Text
from .profiles import BASE, profile

# gradual dynamics written as words ("cresc. - - -", "(dim.)"): placed like dynamics, under their own staff
DYNAMIC_TEXT = re.compile(r'^\(?(?:cresc(?:endo)?|decresc(?:endo)?|dim(?:inuendo)?)\.?\)?$', re.I)
ELISIONS = '\u203f\ue550\ue551\ue552'  # the tie under two syllables on one note: Unicode's, SMuFL's three widths
VOLTA_NUMBER = re.compile(r'^\s*\d+\s*\.?(?:\s*[,.]\s*\d+\s*\.?)*\s*$')


def read_voltas(system, P, texts, sp, fnt=BASE):
    """Volta (first/second ending) brackets over a system: a horizontal line above its top staff with a
    hook down at its start, the number ("1.", "1, 2.") inside after the hook, and a hook at its end when
    the ending is closed. A bracket starting at the system's start without a number continues the
    previous system's. The number is a text, or digits of the music font (LilyPond). Returns [(x0, x1, numbers or None,
    closed, staves)], `staves` those it is printed over: choirs print it once, some scores over several staves."""
    top = system[0]
    out = []

    def hook(x, y):
        return any(abs(vx - x) < 0.6 and abs(vy0 - y) < 0.6 and sp < vy1 - vy0 < 5 * sp
                   for vx, vy0, vy1, vw in P.vlines)
    for st in system:
        for x0, x1, y, w in P.hlines:
            if not (st.top - 7 * sp < y < st.top - 0.8 * sp and x1 - x0 > 3 * sp
                    and st.x0 - sp <= x0 and x1 <= st.x1 + sp) or not hook(x0, y):
                continue
            num = [t for t in texts if t.kind is None and VOLTA_NUMBER.match(t.text)
                   and x0 - 0.5 <= t.x0 < x0 + 3 * sp and y < t.y < y + 4 * sp]
            digits = sorted((g for g in P.symbols if g.c in fnt.TIME_DIGITS and x0 - 0.5 <= g.x < x0 + 5 * sp
                             and y < g.y < min(y + 4 * sp, st.top)), key=lambda g: g.x)
            if num:
                num[0].kind = 'volta'
                numbers = tuple(int(n) for n in re.findall(r'\d+', num[0].text))
            elif digits:
                numbers = tuple(fnt.TIME_DIGITS[g.c] for g in digits)
            elif x0 < st.x0 + 6 * sp:
                numbers = None  # continued from the previous system
            else:
                continue
            if st is top:
                out.append((x0, x1, numbers, hook(x1, y), [st]))
            else:
                for v in out:
                    if abs(v[0] - x0) < sp and abs(v[1] - x1) < sp:
                        v[4].append(st)
    return sorted(out, key=lambda v: v[:2])  # (numbers may be None: not comparable)


def count_hyphens(L):
    """(typed as '-', drawn as short lines) lyric hyphens of a page."""
    sp, lyr = L.sp, [t for t in L.P.texts if t.kind == 'lyric']
    typed = sum(t.text.count('-') for t in lyr)
    drawn = sum(1 for x0, x1, y, w in L.P.hlines if x1 - x0 < 1.5 * sp and any(
        t.y - 0.7 * t.size < y < t.y - 0.05 * t.size and t.x0 - 3 * sp < x0 < t.x1 + 3 * sp
        for t in lyr))
    return typed, drawn


def lyric_convention(fnt, page, score):
    """The profile to read a page's lyrics with, from `count_hyphens` of the page and of the score: hyphens drawn as short
    lines in the lyric rows (then a '-' typed in a syllable is text, and syllables PyMuPDF merges into one span are split at
    character gaps), or typed as '-' (then every '-' after a letter ends a syllable). On a page with neither, as in the rest
    of the score; without any, the profile's own setting (its prior)."""
    for typed, drawn in (page, score):
        if drawn > typed:
            return profile(fnt, LYRIC_GAP_SPLIT=0.04, LYRIC_DASH_HYPHEN=False, LYRIC_HYPHEN_SPLIT=False)
        if typed > drawn:
            return profile(fnt, LYRIC_GAP_SPLIT=None, LYRIC_DASH_HYPHEN=True, LYRIC_HYPHEN_SPLIT=True)
    return fnt


# how a string player plays: a style of texts holding nothing else is no lyrics ("arco" among others may be a word sung)
PLAYING = {'pizz', 'pizz.', 'arco'}
FIGURE_CHARS = set('0123456789+♯♭♮')
PAGE_NUMBER = re.compile(r'^[-\u2013\u2014]\s*\d+\s*[-\u2013\u2014]$')  # "- 2 -"
FIGURE_ACC = {-2: 'flat-flat', -1: 'flat', 0: 'natural', 1: 'sharp', 2: 'double-sharp'}


def music_figure_digits(by_staff, systems, sp, fnt):
    """Time digits of the music font below their staff (LilyPond's figured bass), as texts `figured_bass` reads:
    one per digit, the digit as its character, in a style of (font, half the font size: the digit's height)."""
    out = []
    for sys_ in systems:
        for st in sys_:
            for g in by_staff.get(id(st), ()):
                if g.c in fnt.TIME_DIGITS and g.y > st.yb + 1 * sp:
                    d = str(fnt.TIME_DIGITS[g.c])
                    out.append(Text(font=g.font, size=round(g.size / 2, 1), text=d, x0=g.bbox[0], x1=g.bbox[2],
                                    y=g.y, top=g.y - g.size / 2, flags=0, chars=[(d, g.bbox[0], g.bbox[2])],
                                    glyph=g))
    return out


def figure_band(systems, sp):
    """{id(staff): (staff, y from, y to)}: where its figured bass may stand."""
    band = {}
    for sys_ in systems:
        for i, st in enumerate(sys_):
            # (nearer this staff than the next one: a measure number over the next staff is no figure)
            hi = (st.yb + sys_[i + 1].top) / 2 if i + 1 < len(sys_) else st.yb + 8 * sp
            band[id(st)] = (st, st.yb + 1 * sp, hi)
    return band


def figure_style(L, known=None):
    """The style of a page's figured bass and its texts: ((font, size), [Text]), or (None, []). Small upright digits in a
    text font under a staff (one span per digit or per run, "4 3"), stacked one text line apart on level rows (fingerings
    follow the noteheads; figures don't). A text style is figures when no word of it under a staff holds a letter and its
    digits stand on such rows, in the upper half of the gap below their staff; three of them at least, or any of the
    style `known` (the score's)."""
    sp, band = L.sp, figure_band(L.systems, L.sp)

    def staff_over(y):
        return next((st for st, lo, hi in band.values() if lo < y < hi), None)
    styles = collections.defaultdict(list)
    wordy = set()
    for t in L.P.texts:
        if t.kind is not None or staff_over(t.y) is None:
            continue
        txt = t.text.strip()
        if not t.flags & 2 and all(c in FIGURE_CHARS or c.isspace() for c in txt):
            styles[(t.font, t.size)].append(t)
        elif any(c.isalpha() for c in txt):
            wordy.add((t.font, t.size))

    def level_rows(ts, size):
        # per staff: a few rows, stacked about one text line apart
        per = collections.defaultdict(list)
        for t in ts:
            per[id(staff_over(t.y))].append(t.y)
        for ys in per.values():
            rows = [sum(r) / len(r) for r in cluster(ys, 0.5 * sp)]
            if len(rows) > 4 or any(not 0.7 * size <= b - a <= 1.7 * size for a, b in zip(rows, rows[1:])):
                return False
        return True
    found = [(len(ts), style) for style, ts in styles.items() if style not in wordy and (len(ts) >= 3 or style == known)
             and level_rows(ts, style[1])]
    style = max(found, key=lambda f: f[0])[1] if found else None
    return style, styles.get(style, [])


def figure_digits(L, texts):
    """The digits of a page's figured bass, `texts` (from `figure_style`), marked `kind = 'figure'`: {id(staff): items
    [x0, x1, y, 'digit', character]}."""
    band = figure_band(L.systems, L.sp)
    items = collections.defaultdict(list)
    for t in texts:
        t.kind = 'figure'
        st = next(st for st, lo, hi in band.values() if lo < t.y < hi)
        items[id(st)] += [[x0, x1, t.y, 'digit', c] for c, x0, x1 in t.chars if c.strip()]
    return items


def figure_depths(L, items):
    """Depth of the top row of figures below each staff that has some, in staff spaces."""
    staves = {id(st): st for st in L.staves}
    return [round((min(it[2] for it in its) - staves[sid].yb) / L.sp, 2) for sid, its in items.items() if its]


def figured_bass(L, items, found, conv):
    """Figured bass under the staves, from its digits (`items`, changed; `found`: their style on this page, or None): with
    the music font's accidentals in the same rows, alone (an altered third) or beside a digit, and a short steep stroke
    across a slashed digit. Accidentals of a staff without digits (thirds only) are figures when smaller than the notes'
    accidentals, attached to no note, and level with each other (two at least on the page) or at the depth of the score's
    figures. Takes the figures' accidentals out of `L.by_staff`. Returns {id(staff): [(x, figures)]} by column, figures from
    the top: (prefix, number, suffix), each None or a MusicXML value (number a string)."""
    fnt, sp, hsize, by_staff, strokes = L.fnt, L.sp, L.hsize, L.by_staff, L.P.strokes
    band = figure_band(L.systems, sp)
    known = found or conv.figure_style
    size = known[1] if known else 2 * sp  # (a text size, for the tolerances)
    dys = sorted(conv.figure_depths)
    dy = dys[len(dys) // 2] if dys else None  # the top row's depth below the staff (sp)
    # the figures' accidentals: below the staff, attached to no note, on the rows of the digits; on a staff without
    # digits (raised or lowered thirds only), smaller than the notes' accidentals and level with each other
    # (two at least on the page) or at the depth of the figures
    alone = []
    # (an accidental of the band may have gone to the next staff, nearer: figures between two systems)
    holder = {id(g): sid for sid, gs in by_staff.items() for g in gs if g.c in fnt.ACCID}
    accs = [g for gs in by_staff.values() for g in gs if g.c in fnt.ACCID]
    heads = collections.defaultdict(list)
    for sid, gs in by_staff.items():
        heads[sid] = [g for g in gs if g.c in fnt.NOTEHEADS]
    for st, lo, hi in band.values():
        rows = [it[2] for it in items[id(st)]]
        for g in accs:
            if not lo < g.y < hi or g.y < st.yb + 1.5 * sp:
                continue
            if any(abs(h.y - g.y) < 0.3 * sp and 0 < h.x - g.x < 5 * sp for h in heads[id(st)] + heads[holder[id(g)]]):
                continue  # an accidental of a note (with ledger lines)
            if rows:
                if min(rows) - 0.6 * size < g.y < max(rows) + 1.7 * size:  # (rows: stacked, one may hold no digit)
                    items[id(st)].append([g.bbox[0], g.bbox[2], g.y, 'acc', FIGURE_ACC.get(fnt.ACCID[g.c], 'sharp'), g])
            elif hsize and g.size < 0.9 * hsize:
                alone.append((st, g, (g.y - st.yb) / sp))
    level = []
    if alone:
        groups = cluster([d for _, _, d in alone], 0.5)
        level = [d for grp in groups for d in grp if len(grp) >= 2] if found is None else []
    for st, g, d in alone:
        if d in level or (dy is not None and -0.6 * size / sp < d - dy < 3.5 * size / sp):
            items[id(st)].append([g.bbox[0], g.bbox[2], g.y, 'acc', FIGURE_ACC.get(fnt.ACCID[g.c], 'sharp'), g])
    taken = {id(it[5]) for its in items.values() for it in its if it[3] == 'acc'}
    for sid in {holder[i] for i in taken}:
        by_staff[sid] = [g for g in by_staff[sid] if id(g) not in taken]
    for its in items.values():
        for it in its:
            if it[3] == 'acc':
                del it[5]  # (figure_columns: a slash is the 6th item of a digit)
    out = {}
    for sid, its in items.items():
        for it in its:
            if it[3] == 'digit':
                for x0, y0, x1, y1 in strokes:
                    if min(x0, x1) < it[1] and max(x0, x1) > it[0] and it[2] - size < max(y0, y1) and min(y0, y1) < it[2]:
                        # '/' rises to the right (y grows downward)
                        it.append('slash' if (y1 - y0) * (x1 - x0) < 0 else 'back-slash')
                        break
        out[sid] = figure_columns(its, size)
    return out


def figure_columns(items, size):
    """Columns of figures from items [x0, x1, y, 'digit' | 'acc', value(, slash)]: items whose centres are
    within 0.6 text size are a column, unless two digits would share a row ("343" set tight: three figures);
    in a column, items within 0.6 text size of height are one figure, an accidental before its digit the
    prefix, after it the suffix. Returns [(x, [(prefix, number, suffix)])]."""
    cols = []
    for it in sorted(items, key=lambda it: (it[0] + it[1]) / 2):
        c = (it[0] + it[1]) / 2
        if cols and c - cols[-1][-1][0] < 0.6 * size and not (it[3] == 'digit' and any(
                o[3] == 'digit' and abs(o[2] - it[2]) < 0.6 * size for _, o in cols[-1])):
            cols[-1].append((c, it))
        else:
            cols.append([(c, it)])
    out = []
    for col in cols:
        figs = []
        for row in cluster([it[2] for _, it in col], 0.6 * size):
            row_its = sorted((it for _, it in col if row[0] <= it[2] <= row[-1]), key=lambda it: it[0])
            digits = [it for it in row_its if it[3] == 'digit' and it[4] != '+']
            num = ''.join(it[4] for it in digits) or None
            prefix = suffix = None
            for it in row_its:
                if it[3] == 'acc' or it[4] in '♯♭♮':
                    v = it[4] if it[3] == 'acc' else {'♯': 'sharp', '♭': 'flat', '♮': 'natural'}[it[4]]
                    if digits and it[0] >= digits[-1][1] - 0.5:
                        suffix = v
                    else:
                        prefix = v
                elif it[4] == '+':
                    suffix = 'plus'
            slashed = [it[5] for it in digits if len(it) > 5]
            if slashed and suffix is None:
                suffix = slashed[0]
            if num is not None or prefix or suffix:
                figs.append((prefix, num, suffix))
        if figs:
            out.append((min(it[0] for _, it in col), figs))
    return out


def attach_figures(sd, cols, sp):
    """Give each figure column its event: the last chord or rest of the staff starting at or before it
    (the first one if none), with the fraction of the way to the next event or barline where the column
    stands further on (several figures over one held note). Stored in `Note.figures` (the chord's first head)
    or a rest's 'figures': [(fraction, figures)]."""
    events = sorted([(ch[0].x, ch) for ch in sd.chords] + [(r.x, r) for r in sd.rests
                                                              if not r.invisible], key=lambda e: e[0])
    if not events:
        return
    per = collections.defaultdict(list)
    for x, figs in cols:
        before = [e for e in events if e[0] <= x + 0.5 * sp]
        per[id((before[-1] if before else events[0])[1])].append((x, figs))
    for ex, ev in events:
        got = per.get(id(ev))
        if not got:
            continue
        # (the first column is at the note, wherever it is printed; the others part of the way on)
        x0 = min(ex, got[0][0])
        nxt = [e[0] for e in events if e[0] > ex + 0.5 * sp] + [b for b in sd.bars if b > ex + 0.5 * sp]
        end = min(nxt) if nxt else None
        figs_ = [(0.0 if i == 0 or end is None or end <= x0 else min(max((x - x0) / (end - x0), 0.0), 0.95), figs)
                 for i, (x, figs) in enumerate(got)]
        if isinstance(ev, Rest):
            ev.figures = figs_
        else:
            ev[0].figures = figs_


def lyrics_for_staff(st, sd, lt, hl, sp, where, log, fnt=BASE):
    """Syllables of each lyric line under this staff, aligned with the notes in order. Hyphens are short
    horizontal lines between syllables (a trailing '-' in the text also counts)."""
    # rows: syllables at heights within 0.15 text sizes of the next one up (a chain: a syllable set a little lower than
    # the line's others, Sibelius, joins it even past that from its highest one)
    rows = collections.defaultdict(list)
    key = prev = None
    for t in sorted(lt, key=lambda t: t.y):
        if prev is None or t.y - prev >= 0.15 * t.size:
            key = t.y
        rows[key].append(t)
        prev = t.y
    heads = sorted((ch[0] for ch in sd.chords), key=lambda h: h.x)
    # rows of one verse: a row beside (not under) the previous one is the same verse, moved up or
    # down by the program (Sibelius: a syllable continued from the previous system); so is one less than 3/4 of a text size
    # under it with no syllable under another's (verses are a text size apart at least: nearer, their letters would touch)
    def under(y1, y2):
        return y2 - y1 >= 0.75 * rows[y2][0].size or any(t.x0 < u.x1 and u.x0 < t.x1 for t in rows[y1] for u in rows[y2])
    verses = []
    for yv in sorted(rows):
        a, b = min(t.x0 for t in rows[yv]), max(t.x1 for t in rows[yv])
        if verses and all(b < min(t.x0 for t in rows[y]) or a > max(t.x1 for t in rows[y]) for y in verses[-1]) \
                or verses and not any(under(y, yv) for y in verses[-1]):
            verses[-1].append(yv)
        else:
            verses.append([yv])
    for vi, ys in enumerate(verses, 1):
        toks = sorted((t for yv in ys for t in rows[yv]), key=lambda t: t.x0)
        size = toks[0].size
        # (not a speck: the 0.12 pt cap of a tie running off the system's end, Encore)
        hy = [(x0, x1) for x0, x1, y, w in hl if 0.1 * sp < x1 - x0 < 1.5 * sp
              and any(yv - 0.7 * size < y < yv - 0.05 * size for yv in ys)]
        # PyMuPDF may put several syllables in one span: split at spaces and at gaps between characters
        words, fonts_ = [], []  # (fonts_: the font of each word)
        for t in toks:
            cur, prev_x1 = [], None
            # (gaps between characters split only where the program merges syllables into one span,
            # MuseScore; elsewhere glyph boxes may leave small gaps inside words)
            for k, (c, x, xe) in enumerate(t.chars):
                rest = ''.join(ch[0] for ch in t.chars[k + 1:]).split(' ')[0]
                if c == '-' and fnt.LYRIC_HYPHEN_SPLIT and cur and (not rest or any(ch.isalpha() for ch in rest)):
                    # (a '-' followed by punctuation only, "ist ab-, ist abgefallen", is a word broken off:
                    # one syllable as printed)
                    # a hyphen between two syllables set without spaces ("vis-ce-ra", Finale)
                    words.append(cur)
                    words.append([(c, x, xe)])
                    cur, prev_x1 = [], xe
                    continue
                if c == ' ' or (fnt.LYRIC_GAP_SPLIT and prev_x1 is not None and x - prev_x1 > fnt.LYRIC_GAP_SPLIT * size):
                    if cur:
                        words.append(cur)
                    cur = []
                if c != ' ':
                    cur.append((c, x, xe))
                prev_x1 = xe
            if cur:
                words.append(cur)
            fonts_ += [t.font] * (len(words) - len(fonts_))
        joined = []
        # (in their order on the line: a hyphen may be printed in the gap inside another text, "vais seaux,", Finale)
        for w, font in sorted(zip(words, fonts_), key=lambda wf: wf[0][0][1]):
            # a syllable goes on in another font (a phonetic sign its font lacks: "[", "\u0254\u0303", "]"), touching; or an
            # elision sign ties two syllables sung on one note, a sign of its own between them; or its punctuation is a text
            # of its own ("A" "...")
            if joined:
                pw, pfont = joined[-1]
                gap = w[0][1] - pw[-1][2]
                if ((font != pfont or all(is_mark(c) for c, _, _ in w)) and abs(gap) < 0.03 * size) \
                        or (gap < 0.5 * size and (pw[-1][0] in ELISIONS or (len(w) == 1 and w[0][0] in ELISIONS))):
                    joined[-1] = (pw + w, font)
                    continue
            joined.append((w, font))
        words = [[('\u203f' if c in ELISIONS else c, x, xe) for c, x, xe in w] for w, _ in joined]
        syl = []
        for w in words:
            # the text is kept as printed (a '-' typed in a syllable is part of it); hyphens drawn
            # by MuseScore between syllables are lines
            txt = "".join(c for c, _, _ in w)
            dash = bool(fnt.LYRIC_DASH_HYPHEN and len(txt) > 1 and txt.endswith('-'))
            syl.append(dict(text=txt[:-1] if dash else txt, x0=w[0][1], x1=w[-1][2], cx=(w[0][1] + w[-1][2]) / 2,
                            hy_after=dash, v=vi))
        # a syllable printed over another one (mostly inside its width, on the same row: a stray character left by
        # the editor, an italic "d" over "Her-") is dropped, with a warning; the line is kept. Not two syllables of
        # comparable widths overlapping (Encore sets "Gon" and "Don", "mem" and "que" of two close notes into each other)
        # (before the hyphens are given out: it would take that of the syllable it stands on)
        for s_ in [s_ for s_ in syl if s_['text'].strip('-')]:
            over = next((o for o in syl if o is not s_ and o["x1"] - o["x0"] > 2 * (s_["x1"] - s_["x0"])
                         and min(o['x1'], s_['x1']) - max(o['x0'], s_['x0']) > 0.5 * (s_['x1'] - s_['x0'])), None)
            if over is not None:
                log(f"{where}: lyric {s_['text']!r} printed over {over['text']!r}: dropped")
                syl.remove(s_)
        # hyphens typed as text (Finale): a token of only '-' between two syllables
        for s_ in [s_ for s_ in syl if set(s_['text']) == {'-'}]:
            i = syl.index(s_)
            if i > 0:
                syl[i - 1]['hy_after'] = True
            elif i + 1 < len(syl):
                syl[i + 1]['hy_before'] = True
            syl.remove(s_)
        if not syl:
            continue
        for x0, x1 in hy:
            prev = [s for s in syl if s['x1'] <= x0 + 0.5]
            if prev:
                max(prev, key=lambda s: s['x1'])['hy_after'] = True
            elif x1 <= syl[0]['x0'] + 0.5:
                syl[0]['hy_before'] = True
        if fnt.LYRIC_WORD_SPACE:
            # pieces of a word set too close for a hyphen (LilyPond leaves it out): nearer than a word space
            for a, b in zip(syl, syl[1:]):
                if not a.get('hy_after') and not b.get('hy_before') \
                        and -0.5 < b['x0'] - a['x1'] < fnt.LYRIC_WORD_SPACE * size:
                    a['hy_after'] = True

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
            for kind, x, obj in m.events:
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
    # (a line of digits alone is the page number: an edition's page "91" over the composer's line)
    hdr = sorted((t for t in first_page_info if not t.text.strip().isdigit()), key=lambda t: t.y)
    info = {}
    if not hdr:
        return info
    big = max(t.size for t in hdr)
    title = [t for t in hdr if t.size == big]
    info['title'] = "\n".join(t.text.strip() for t in title)
    rest = [t for t in hdr if t.size != big]
    centred = [t for t in rest if abs((t.x0 + t.x1) / 2 - width / 2) < width * 0.1]
    if centred:
        info['subtitle'] = "\n".join(t.text.strip() for t in centred)
    right = [t for t in rest if t not in centred and t.x1 > width * 0.6]
    leftcol = [t for t in rest if t not in centred and t.x0 < width * 0.4]
    if right:
        block = [right[0]]
        for t in right[1:]:
            if t.y - block[-1].y <= 1.3 * block[-1].size:
                block.append(t)
            else:
                break
        info['composer'] = "\n".join(t.text.strip() for t in block)
    arr = [t for t in rest if t.text.strip().lower().startswith(('arr', 'arranged', 'arrangement'))]
    if arr:
        txt = arr[0].text.strip()
        info['arranger'] = txt.split(':', 1)[1].strip() if ':' in txt else txt
        leftcol = [t for t in leftcol if t is not arr[0]]
        if info.get('composer', '').startswith(txt):
            del info['composer']
    if right:
        # a lyricist line is not larger than the composer's (larger left texts: part name, movement title)
        leftcol = [t for t in leftcol if t.size <= max(b.size for b in block) + 0.1]
    if leftcol:
        info['lyricist'] = "\n".join(t.text.strip() for t in leftcol)
    return info


def title_page(doc, n):
    """The title on the title pages (the first `n` pages, without music), for a score whose first page of music has
    none: the largest text there, if clearly larger (1.5 times) than any other; else None."""
    lines = [(round(s['size'], 1), s['text'].strip()) for pn in range(n)
             for b in doc[pn].get_text('dict')['blocks'] for ln in b.get('lines', ()) for s in ln['spans']
             if s['text'].strip()]
    if not lines:
        return None
    big = max(size for size, _ in lines)
    title = [t for size, t in lines if size == big]
    others = [size for size, _ in lines if size != big]
    if len(title) <= 3 and others and big >= 1.5 * max(others) and any(c.isalpha() for t in title for c in t):
        return "\n".join(dict.fromkeys(title))
    return None


def first_event(sd):
    """x of the staff's first note or rest in the system (a line starting before it continues one from the previous
    system)."""
    return min([ch[0].x for ch in sd.chords] + [r.x for r in sd.rests], default=sd.staff.x1)


def met_note(t, fnt):
    """Whether a text holds a metronome note."""
    # (a metronome note that is a letter, Maestro's 'q', is one in the music font, in MET_FONTS, or as a word of its
    # own in a text with an '=' ("q = 66" in a text font): otherwise a letter, "Aquela que...")
    txt = t.text
    if fnt.MET_FONTS:
        return t.font.split('+')[-1] in fnt.MET_FONTS and any(c in fnt.MET_NOTES for c in txt)

    def alone(k):
        return not (k > 0 and txt[k - 1].isalpha()) and not (k + 1 < len(txt) and txt[k + 1].isalpha())
    return any(c in fnt.MET_NOTES and (t.music or not c.isascii() or not c.isalpha()
                                       or ('=' in txt and alone(k))) for k, c in enumerate(txt))


def classify_texts(L, texts):
    """Sets the kind of labels, header lines, measure numbers and tuplet numbers."""
    P, fnt, staves, systems, sp = L.P, L.fnt, L.staves, L.systems, L.sp
    # ---- text: labels, header/footer, lyrics, expressions ----

    def header_aligned(t):
        return abs((t.x0 + t.x1) / 2 - P.width / 2) < 0.05 * P.width \
            or t.x1 > staves[0].x1 - 2 * sp or t.x1 < staves[0].x0

    def over_music(t):
        # a tempo text set high above the first staff ("Joyfully" over a metronome mark): it starts after
        # the staff's beginning and is not laid out like a header line
        return t.y > staves[0].top - 12 * sp and t.x0 > staves[0].x0 + 2 * sp and not header_aligned(t)
    for t in texts:
        near_st = min(staves, key=lambda s: abs(s.center - t.y))
        sys_number = t.text.strip().isdigit() and t.y < near_st.top \
            and any(sys_[0] is near_st for sys_ in systems)  # (a measure number, below)
        if t.x1 < near_st.x0 + 0.5 and near_st.top - 2 * sp <= t.y <= near_st.yb + 3 * sp and not sys_number \
                and not CODA_WORD.match(t.text):
            t.kind = 'label'
            t.label_staff = near_st
        elif (t.y < staves[0].top - 6 * sp and not over_music(t)) \
                or (t.y < staves[0].top - 2.5 * sp and header_aligned(t)) \
                or (t.y < staves[0].top and header_aligned(t) and PAGE_NUMBER.match(t.text.strip())):
            # the header: well above the first staff, or a little above it but laid out like a header line
            # (centred on the page, flush right, or left of the staves), unlike a tempo mark over the music
            t.kind = 'header'
        elif t.text.strip().isdigit() and t.flags & 2:
            # italic digits: measure number at the start of a system, else a tuplet number, or either (Finale numbers measures
            # inside a system too: a tuplet only where a beam group or a bracket confirms it)
            t.kind = 'measure-number' if t.x0 < near_st.x0 + 2 * sp else 'tuplet' if fnt.text_tuplets else 'maybe-tuplet'
        elif t.text.strip().isdigit() and t.x0 < near_st.x0 + 2 * sp and t.y < near_st.top \
                and any(sys_[0] is near_st for sys_ in systems):
            # upright digits at the start of a system, above its top staff: a measure number (LilyPond)
            t.kind = 'measure-number'
        elif t.text.strip().isdigit() and t.x0 < near_st.x0 + 2 * sp and 0 < t.y - near_st.bar1 < 6 * sp \
                and any(sys_[-1] is near_st for sys_ in systems):
            # or below its last staff (Finale): before the clef ends, where no lyric or figure starts
            t.kind = 'measure-number'
    # the end of a metronome mark's line, in another style ("q = 40 - stets" then a bold italic "pp"), is no header
    # line by itself, wherever it stands on the page (a running header may be set in several styles too)
    for t in sorted(texts, key=lambda t: t.x0):
        if t.kind == 'header' and any(
                o.kind is None and over_music(o) and o.y < staves[0].top and abs(o.y - t.y) < 0.5
                and o.font != t.font and '=' in o.text
                and abs(t.x0 - o.x1) < 0.5 * t.size for o in texts):
            t.kind = None


def add_music_figures(L):
    """Adds the digits that may be LilyPond's figured bass to the texts. It sets them in its music font, as time digits of a
    smaller size under the staff (a time signature stands inside it): each a text of its own here, sized as drawn (a time
    digit is 2 spaces tall, half its em); `drop_music_figures` puts back those that are none."""
    L.P.texts.extend(music_figure_digits(L.by_staff, L.systems, L.sp, L.fnt))


def drop_music_figures(L):
    texts, by_staff = L.P.texts, L.by_staff
    if any(t.glyph is not None for t in texts):
        taken = {id(t.glyph) for t in texts if t.glyph is not None and t.kind == 'figure'}
        for k in by_staff:
            by_staff[k] = [g for g in by_staff[k] if id(g) not in taken]
        texts[:] = [t for t in texts if t.glyph is None]


def continue_header(L, texts):
    """A line right under a header line, aligned with it, continues it."""
    staves, sp = L.staves, L.sp
    # a line right under a header line, aligned with it, continues it ("(1833-97)" under the composer)
    for t in sorted(texts, key=lambda t: t.y):
        if t.kind is None and t.y < staves[0].top and any(
                h.kind == 'header' and 0 < t.y - h.y <= 1.5 * h.size
                and min(abs(t.x0 - h.x0), abs(t.x1 - h.x1),
                        abs(t.x0 + t.x1 - h.x0 - h.x1) / 2) < sp for h in texts):
            t.kind = 'header'


def lyric_bands(L):
    """{id(staff): (y from, y to)}: where its lyrics may stand."""
    sp, band = L.sp, {}
    for sys_ in L.systems:
        for i, st in enumerate(sys_):
            band[id(st)] = (st.yb + 1 * sp, sys_[i + 1].top if i + 1 < len(sys_) else st.yb + 12 * sp)
    return band


def lyric_candidates(L, band):
    """The texts that may be lyrics: in the band below a staff."""
    return [t for t in L.P.texts if t.kind is None and any(lo < t.y < hi for lo, hi in band.values())]


def lyric_words(L):
    """(the dominant (font, size) of the texts below a page's staves or None, its words, whether they are dense enough for
    lyrics). Lyrics give most notes of their staff a syllable; texts below the staves of an instrumental score (cresc., con
    sord.) are a few per system. A style is the score's lyrics once a page shows it dense enough (another page may have few
    syllables, e.g. a short ending); never dense, it is text (expressions)."""
    band = lyric_bands(L)
    cand = lyric_candidates(L, band)
    style = collections.Counter((t.font, t.size) for t in cand).most_common(1)
    if not style:
        return None, 0, False
    style = style[0][0]
    words = [t for t in cand if (t.font, t.size) == style]
    under = {id(st) for t in words for sys_ in L.systems for st in sys_ if band[id(st)][0] < t.y < band[id(st)][1]}
    heads = sum(1 for g in L.mus if g.c in L.fnt.NOTEHEADS and id(L.staff_of(g.y)) in under)
    nwords = sum(len(t.text.split()) for t in words)
    sung = any(w.lower() not in PLAYING for t in words for w in t.text.split())
    return style, nwords, sung and nwords >= 0.25 * heads


def mark_lyrics(L, lyr_style):
    """Lyrics: the texts in the lyrics' style."""
    P, systems, band = L.P, L.systems, lyric_bands(L)
    for t in lyric_candidates(L, band):
        if (t.font, t.size) == lyr_style and not any(
                b.x0 - 1 <= t.x0 and t.x1 <= b.x1 + 1 and b.y0 <= t.y <= b.y1 + 1 for b in P.boxes):
            t.kind = 'lyric'
            t.staff = next(st for sys_ in systems for st in sys_ if band[id(st)][0] < t.y < band[id(st)][1])


def is_mark(c):
    """A punctuation mark, not a hyphen."""
    return c != '-' and all(unicodedata.category(k).startswith('P') for k in c)


def text_rows(items, text=lambda t: t):
    """Items holding a text (`text` of each) in rows of one height, each within 0.1 text sizes of the next one up."""
    rows, y = [], None
    for it in sorted(items, key=lambda it: text(it).y):
        t = text(it)
        if y is None or t.y - y > 0.1 * t.size:
            rows.append([])
        rows[-1].append(it)
        y = t.y
    return rows


def verse_rows(L, known=()):
    """The rows of text that may be another verse of the lyrics in a font of its own (the same text in another alphabet, a
    translation in italics): right under a row of lyrics, its words under that row's: [(words, [Text])]. A word or two in italics may
    be an expression as well ("unis.", "stagger breath"): a verse if the score has longer rows in that font (`known`: the
    fonts found so, which may have fewer words than the row above)."""
    band, out = lyric_bands(L), []
    rows = collections.defaultdict(list)
    for t in lyric_candidates(L, band):
        st = next(st for sys_ in L.systems for st in sys_ if band[id(st)][0] < t.y < band[id(st)][1])
        rows[id(st), t.font, t.size].append(t)
    for (sid, font, size), row in ((k, row) for k, ts in rows.items() for row in text_rows(ts)):
        y, words = row[0].y, [t for t in row if any(c.isalpha() for c in t.text)]
        over = [u for u in L.P.texts if u.kind == 'lyric' and id(u.staff) == sid and u.size == size
                and 0.8 * size < y - u.y < 1.8 * size]
        starts = [x for u in over for (c0, _, _), (c, x, _) in zip([(' ', 0, 0)] + u.chars, u.chars)
                  if c.strip() and not c0.strip()]
        under = [t for t in words if any(abs(next(x for c, x, _ in t.chars if c.strip()) - x0) < size for x0 in starts)]
        if over and words and len(under) >= 0.8 * len(words) and (font in known or 2 * len(words) >= len(over)):
            out.append((len(words), row))
    return out


def same_slant(L, row):
    """Whether a row of text is upright or italic as the lyrics above it."""
    return all(u.flags & 2 == row[0].flags & 2 for u in L.P.texts if u.kind == 'lyric' and 0 < row[0].y - u.y < 1.8 * u.size)


def mark_underlay(L, lyr_style, conv):
    """Lyrics in another font than the others, on a lyric row."""
    P, texts, fnt, systems, staff_of, mus, band = L.P, L.P.texts, L.fnt, L.systems, L.staff_of, L.mus, lyric_bands(L)
    cand = lyric_candidates(L, band)
    if lyr_style is not None:
        # syllables set in another font of the lyrics' size (an editor's italic text underlay, "die Kro-ne"): lyrics
        # where they stand on a lyric row, the baseline of a syllable of their staff (a few words in a line) or a
        # height below a staff where the score has lyrics (a whole line)
        def lyric_row_heights():
            hs = set()
            for st_ in {id(t.staff): t.staff for t in texts if t.kind == 'lyric'}.values():
                ys = [t.y for t in texts if t.kind == 'lyric' and t.staff is st_]
                hs.add(round((min(ys) - st_.yb) / st_.sp, 1))
            return hs
        # (and, like the lyric style, only as a row dense enough for lyrics: "(cresc.)" or "Tutti" beside a stray
        # syllable is an expression)
        row_hs = lyric_row_heights()
        L.verses = {id(t) for n, row in verse_rows(L, conv.verse_fonts) for t in row
                    if n >= 3 or same_slant(L, row) or row[0].font in conv.verse_fonts}
        rows_ = collections.defaultdict(list)
        for t in cand:
            if t.kind is not None or t.size != lyr_style[1] or any(
                    b.x0 - 1 <= t.x0 and t.x1 <= b.x1 + 1 and b.y0 <= t.y <= b.y1 + 1 for b in P.boxes):
                continue
            st_ = next(st for sys_ in systems for st in sys_ if band[id(st)][0] < t.y < band[id(st)][1])
            mates = [u_ for u_ in texts if u_.kind == 'lyric' and u_.staff is st_ and abs(u_.y - t.y) < 0.5]
            height = (t.y - st_.yb) / st_.sp
            verse = id(t) in L.verses
            usual = mates or verse or any(abs(height - h) < 0.3 for h in row_hs) or conv.lyrics_at(height, 0.3)
            if usual or conv.lyrics_at(height, 0.3, share=0):
                rows_[id(st_), t.font].append((t, st_, mates, 1 if verse else 2 if usual else 4))
        for row in (row for ts in rows_.values() for row in text_rows(ts, lambda r: r[0])):
            st_ = row[0][1]
            mates = {id(u_): u_ for _, _, ms, _ in row for u_ in ms}.values()
            nwords = sum(len(u_.text.split()) for u_ in [t for t, _, _, _ in row] + list(mates))
            heads = sum(1 for g in mus if g.c in fnt.NOTEHEADS and staff_of(g.y) is st_)
            # (where the score seldom has lyrics, a line of them: not "poco cresc.")
            least = min(least for _, _, _, least in row)
            if least == 1 or nwords >= max(least, 0.25 * heads):
                for t, _, _, _ in row:
                    t.kind, t.staff = 'lyric', st_


def lyric_rows(L, lyr_style):
    """({height below its staff, in staff spaces, of a page's rows of lyrics: staves}; {id(staff): y of its first row that may be
    none}). Under a staff, the lyric rows run on at most 1.8 text sizes apart (verses)."""
    lyr = [t for t in L.P.texts if t.kind == 'lyric']
    heights, cuts = collections.Counter(), {}
    for st in {id(t.staff): t.staff for t in lyr}.values():
        rows = sorted({round(t.y, 1) for t in lyr if t.staff is st})
        cut = next((b for a, b in zip(rows, rows[1:]) if b - a > 1.8 * lyr_style[1]), None)
        if cut is not None:
            cuts[id(st)] = cut
        heights.update({round((y - st.yb) / st.sp, 1) for y in rows if cut is None or y < cut - 0.5})
    return heights, cuts


def drop_far_rows(L, heights, cuts, conv):
    """Rows of the lyrics' style too far below a staff are other texts: a row after a wide gap (`lyric_rows`) is lyrics only
    where the score has lyrics at that height below a staff; else a text over the next staff ("sifflé"). Under the page's
    bottom staff, it is the footer ("This edition (c) ..."). `heights`, `cuts`: `lyric_rows` of the page, before another verse
    fills a gap (`mark_underlay`)."""
    for t in L.P.texts:
        if t.kind == 'lyric' and t.y >= cuts.get(id(t.staff), 1e9) - 0.5 and id(t) not in L.verses:
            height = (t.y - t.staff.yb) / t.staff.sp
            if t.staff is L.staves[-1] or not (any(abs(height - h) < 0.75 for h in heights) or conv.lyrics_at(height, 0.75)):
                t.kind = t.staff = None


def mark_footer(L, texts):
    """The footer."""
    P, fnt, staves, sp, mus = L.P, L.fnt, L.staves, L.sp, L.mus
    # footer: text below the last staff and its lyrics
    # (the music reaches down to its lowest lyrics, dashed lines and dynamics: a text level with them is
    # part of it, e.g. "cresc. - - -" under the last staff)
    low = max([staves[-1].yb] + [t.y for t in texts if t.kind == 'lyric']
              + [d[2] + 0.5 * sp for d in P.dashed if d[2] > staves[-1].yb]
              + [g.y + 0.5 * sp for g in mus if g.c in fnt.DYN and g.y > staves[-1].yb])
    for t in texts:
        if t.kind is None and t.y > low + 2 * sp and t.y > staves[-1].yb + 5 * sp:
            t.kind = 'footer'


def read_metronome(L, texts):
    """Metronome marks and metric modulations, with the tempo text before or above them (`Text.tempo`)."""
    fnt, sp = L.fnt, L.sp
    # metronome marks: note glyph (in the text music font) followed by "= N", or a metric modulation:
    # two notes and no number ("(h = h.)"). The run of texts on the line from the first note is read
    # as one mark: notes (a dot right after one, in its text or as a "." of its own), "=", the number.
    for t in sorted(texts, key=lambda t: (round(t.y), t.x0)):
        if t.kind is not None or not met_note(t, fnt):
            continue
        t.kind = 'tempo'
        run, last = [t], t
        while True:
            nxt = [u_ for u_ in texts if u_.kind is None and abs(u_.y - t.y) < 2
                   and -sp <= u_.x0 - last.x1 < 3 * sp]
            if not nxt:
                break
            last_, last = last, min(nxt, key=lambda u_: u_.x0)
            if re.search(r'\d\s*$', last_.text) and re.match(r'\s*[^\W\d_]{2}', last.text) and not met_note(last, fnt):
                break  # (the mark ends with its number: "q = 96 rit. - - -", a text of its own)
            last.kind = 'tempo-part'
            run.append(last)
        notes, num = [], None  # notes: [beat type, dots]
        for u_ in run:
            txt = u_.text
            for k, c in enumerate(txt):
                if c in fnt.MET_NOTES and (u_ is t or met_note(u_, fnt)):
                    notes.append([fnt.MET_NOTES[c], 0])
                elif notes and ((c == fnt.MET_DOT and (u_.music or not c.isalnum()
                                                       or u_.font.split('+')[-1] in fnt.MET_FONTS))
                                or (c == '.' and not txt[:k].strip('.'))):
                    notes[-1][1] += 1  # a dot after a note ("h." or "h" then ".")
            # ("= ca. 100": an approximate tempo)
            m = re.search(r'=\s*(?:(?:ca|c|circa|approx)\.?\s*)?(\d+(?:\.\d+)?)', txt)
            if m:
                num = float(m.group(1))
                num = int(num) if num == int(num) else num
        if num is None and notes and not any('=' in u_.text for u_ in run):
            # a note glyph drawing its own '=' (Capella's): the number right after it
            for u_ in run[1:]:
                m = re.match(r'\s*\(?\s*(\d+(?:\.\d+)?)', u_.text)
                if m:
                    num = float(m.group(1))
                    num = int(num) if num == int(num) else num
                    break
        before = [u_ for u_ in texts if u_ is not t and u_.kind is None and abs(u_.y - t.y) < 2
                  and -sp <= t.x0 - u_.x1 < 3 * sp]
        label = " ".join(b.text.strip() for b in before).strip()
        for b in before:
            b.kind = 'tempo-part'
        x0 = min([t.x0] + [b.x0 for b in before])
        label = label.rstrip('(').strip()
        if not label:
            # a tempo text set on the line just above the metronome mark, starting near it, is its label
            above = [u_ for u_ in texts if u_.kind is None and 0 < t.y - u_.y < 2 * u_.size
                     and abs(u_.x0 - x0) < 3 * sp]
            if above:
                u_ = max(above, key=lambda u_: u_.y)
                u_.kind = 'tempo-part'
                label = u_.text.strip()
        if num is None and len(notes) >= 2:
            t.tempo = (x0, label, tuple(notes[0]) + (None,) + tuple(notes[1]))  # metric modulation
        else:
            # (with a number, the note just before it: "q = q: q = 100" is read as q = 100)
            t.tempo = (x0, label, tuple(notes[-1 if num is not None else 0]) + (num,))


def mark_boxed(L, texts):
    """Texts in a box."""
    P, sp = L.P, L.sp
    for t in texts:
        if t.kind is None:
            t.boxed = any(b.x0 - 1 <= t.x0 and t.x1 <= b.x1 + 1 and b.y0 - 1 <= t.y <= b.y1 + 1
                             and b.width < 6 * sp for b in P.boxes)


def names_above(L, texts):
    """Staff names printed above their staff."""
    fnt, staves, staff_of, mus = L.fnt, L.staves, L.staff_of, L.mus
    # a staff's name printed above it at the system's start (Finale's percussion staves, "Tenor" over a staff
    # entering mid-score): bold upright words starting at the staff's start, before its first note or rest, within
    # 4.5 sp above it, for a staff without a label at its left (lyrics are not bold). Not a text printed again at
    # its x over another staff (a tempo mark repeated over a staff group, Sibelius's "Ruhig")
    left_named = {id(t.label_staff) for t in texts if t.kind == 'label'}
    first_event = {}
    for g in mus:
        if g.c in fnt.NOTEHEADS or g.c in fnt.RESTS:
            s_ = staff_of(g.y)
            if s_.dist(g.y) < 2 * s_.sp and g.x > s_.x0:
                first_event[id(s_)] = min(first_event.get(id(s_), g.x), g.x)
    for t in texts:
        if t.kind is not None or not re.search(r'[^\W\d_]', t.text) or not t.flags & 16 \
                or t.flags & 2 or CODA_WORD.match(t.text):
            continue
        below = [s_ for s_ in staves if 0 < s_.bar0 - t.y <= 4.5 * s_.sp]
        if not below:
            continue
        s_ = min(below, key=lambda s_: s_.bar0 - t.y)
        if any(u is not t and u.text.strip() == t.text.strip() and abs(u.x0 - t.x0) < 3 * s_.sp
               and abs(u.y - t.y) > 2 * s_.sp for u in texts):
            continue
        if id(s_) not in left_named and s_.x0 - 0.5 * s_.sp <= t.x0 \
                and t.x0 < first_event.get(id(s_), s_.x0):
            t.kind = 'label'
            t.label_staff = s_


def upper_text_lines(L, texts):
    """Text lines of the upper of two systems, though nearer the lower one (`Text.system_staff`)."""
    P, systems, sp, staff_of = L.P, L.systems, L.sp, L.staff_of
    # a text line in the gap between two systems whose text and line end stand at the x of one of the upper
    # system's ("dim." under each staff of an ensemble's system: the last one nearer the next system) is the upper
    # system's
    def text_line(t):
        ln = [d for d in P.dashed if abs(d[2] - t.y) < sp and -0.5 < d[0] - t.x1 < 2 * sp]
        return min(ln, key=lambda d: d[0]) if ln else None
    for upper, lower in zip(systems, systems[1:]):
        for t in texts:
            if t.kind is not None or not upper[-1].yb < t.y < lower[0].top or staff_of(t.y) not in lower:
                continue
            d = text_line(t)
            if d and any(u is not t and u.kind is None and u.text.strip() == t.text.strip()
                         and abs(u.x0 - t.x0) < 1 and staff_of(u.y) in upper
                         and text_line(u) and abs(text_line(u)[1] - d[1]) < 1 for u in texts):
                t.system_staff = upper[-1]
