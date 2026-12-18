"""The reading pipeline, its stages in order: `extract`, `layout`, `texts`, then each system with `staff`, `links` and
`parts`. Reading PDFs that draw staff lines, stems and barlines as vector lines and the music symbols as
glyphs of a music font (MuseScore, Finale, Sibelius...): staves, systems, notes, rests, beams, ties
and slurs, lyrics, texts, dynamics, staff labels and groups, up to the `StaffRead`s that
`common.build` assembles into measures.

What differs between programs (glyph tables, symbol encodings, how to tell stems from barlines, voices,
placement habits) is a font profile `fnt` (see `profiles`), given by each backend module. Tolerances are in staff
spaces (`sp`), measured from the staff lines, but for some in points: `lay_out_score` brings unusual sizes to the usual ones.
"""
import collections
import re
import statistics
from fractions import Fraction as F

import pymupdf

from . import common, musicxml, voices
from .apart import is_apart, printed_y
from .common import build, fix_ties, page_layout, single_voice_runs
from .extract import (bar_contours, dashed_arcs, drawn_breves, glyph_lines, merge_beam_pieces, merge_collinear,  # noqa: F401
                      music_fonts, read_hairpins, read_page, resize, stroked_arcs)
from .conventions import Conventions, add
from .graph import check
from .jumps import find_jumps
from .layout import (find_staves, kept_extent, lay_out_lines, lay_out_staves, missing_barlines, same_width_verticals,  # noqa: F401
                     staff_barlines, tick_barlines)
from .links import (dynamic_votes, match_arcs, place_hairpins, read_dynamics, read_tuplets, read_words,  # noqa: F401
                    resolve_open_arcs)
from .model import Glyph, Reading, Rest, SystemRead  # noqa: F401
from .parts import (assign_parts, braced_parts, fill_hidden, join_braced, line_brackets, name_groups, name_staves,  # noqa: F401
                    part_groups, square_brackets, staff_groups)
from .profiles import BASE, profile  # noqa: F401
from .score import make_score
from .staff import cross_staff_beams, layer_voices, lone_time_digits, marks_between_staves, parse_staff, times_in_mid_measure  # noqa: F401
from .texts import (add_music_figures, attach_figures, classify_texts, continue_header, count_hyphens,  # noqa: F401
                    drop_far_rows, drop_music_figures, figure_columns, figure_depths, figure_digits, figure_style,
                    figured_bass, link_hyphens, lyric_convention, lyric_rows, lyric_words, lyrics_for_staff, mark_boxed,
                    mark_footer, mark_lyrics, mark_underlay, names_above, read_header, read_metronome, read_voltas,
                    title_page, upper_text_lines, verse_rows)


def read_staves(L, si, system, where, figures, pageno, log):
    """Reads each staff of a system: its notes, rests and signatures, then the voices. Returns the `SystemRead`."""
    P, fnt, sp, mixed_sizes, by_staff, staff_hsize, stems, barls, beams, mmrests = L.P, L.fnt, L.sp, \
        L.mixed_sizes, L.by_staff, L.staff_hsize, L.stems, L.barls, L.beams, L.mmrests
    sysdata = SystemRead()
    mensur = []  # (x, staff) of the barlines between the staves (Mensurstriche)
    sys_barls = barls + tick_barlines(system, barls, sp, stems + P.vdashed, mensur)
    sys_barls += missing_barlines(system, sys_barls, sp)
    for pi, st in enumerate(system):
        gs = sorted(by_staff[id(st)], key=lambda g: g.x)
        # a staff of another size (e.g. a smaller one) is read with its own staff space
        ssp = st.sp if abs(st.sp - sp) > 0.02 * sp else sp
        sdata = parse_staff(st, gs, stems, sys_barls, beams, ssp, staff_hsize(st.sp), where, log, fnt, sysdata.links,
                            align_sp=max(s_.sp for s_ in system) if mixed_sizes else None)
        sdata.page, sdata.sysno, sdata.glyphs = pageno, si + 1, gs
        sdata.moved, sdata.apart = st.top - printed_y(P, st.top), is_apart(P, st.top)
        sdata.mensur = [x for x, s_ in mensur if s_ is st]
        # an acciaccatura: a short slanted stroke across a grace chord's stem (MuseScore 4)
        for ch in sdata.chords:
            for gch in ch[0].graces:
                s_ = gch[0].stem
                if s_ and any(min(x0, x1) < s_[0] < max(x0, x1) and min(s_[1], gch[0].y) - 0.5 * ssp
                              <= (y0 + y1) / 2 <= max(s_[1], gch[0].y) + 0.5 * ssp
                              for x0, y0, x1, y1 in P.strokes):
                    gch[0].slash = True
        for m in mmrests.get(id(st), ()):
            # (a measure rest: it lasts its measure, `multi` measures in all)
            sdata.rests.append(Rest(x=(m['x0'] + m['x1']) / 2, y=st.center, dur=F(4), glyph='multirest',
                                    w=m['x1'] - m['x0'], multi=m['n']))
        if figures.get(id(st)):
            attach_figures(sdata, figures[id(st)], ssp)
        sysdata.append(sdata)
    for x, n in sorted({(round(x), n) for sd in sysdata for x, n in lone_time_digits(sd, fnt)}):
        log(f"{where}: time signature {n} at x{x} not read")
    for x in sorted({round(x) for sd in sysdata for x in times_in_mid_measure(sd)}):
        log(f"{where}: time signature at x{x} in the middle of a measure: counted from the measure's start")
    marks_between_staves(sysdata, fnt)
    guests = cross_staff_beams(system, sysdata, sp)
    for st, sdata in zip(system, sysdata):
        # (voices are told apart geometrically: rests off their place, stems both ways at one x)
        (fnt.voices or layer_voices)(st, sdata, st.sp if abs(st.sp - sp) > 0.02 * sp else sp, log, where)
    for host, ch, group in guests:
        # (a chord of the beam printed on the neighbouring staff: in the beam's voice, on the beam's staff)
        for h in ch:
            h.voice = common.voice_of('c', group[0])
        sysdata[host].chords = sorted(sysdata[host].chords + [ch], key=lambda c: c[0].x)
    return sysdata


def read_system(L, si, system, lfnt, texts, labels, figures, hairpins, dashed, groups, pageno, conv, log):
    """The `SystemRead` of one system (`lfnt`: the profile its lyrics are read with). What it changes besides is passed in:
    text kinds and staves, staff labels, dashed lines, staff groups."""
    P, fnt, sp, staff_of, arcs = L.P, L.fnt, L.sp, L.staff_of, L.arcs
    where = f"p{pageno} s{si + 1}"
    thick_brackets = line_brackets(L, system)
    groups += thick_brackets
    squares = square_brackets(L, system)
    sysdata = read_staves(L, si, system, where, figures, pageno, log)
    shapes = staff_groups(L, system, sysdata, squares, thick_brackets)
    name_groups(L, system, sysdata, texts, labels)
    join_braced(L, system, sysdata, texts, labels, shapes)
    read_dynamics(L, system, sysdata, where, conv, log)
    place_hairpins(L, system, sysdata, hairpins)
    read_tuplets(L, system, sysdata, where, texts, log)
    # ties and slurs
    # (filled curves left of the staves are braces and bracket ends)
    match_arcs([a for a in arcs if staff_of((a.ya + a.yb) / 2) in system and a.rect.x0 > system[0].x0 - 0.5],
               system, sysdata, sp, where, log, fnt.SLUR_TIPS)
    # lyrics
    for st, sd in zip(system, sysdata):
        lyrics_for_staff(st, sd, [t for t in texts if t.staff is st], P.hlines, sp, where, log, lfnt)
    sysdata.jumps = [j for j in L.jumps if j.staff in system]
    sysdata.voltas = read_voltas(system, P, texts, sp, fnt)
    read_words(L, system, sysdata, texts, dashed, conv)
    name_staves(system, sysdata, labels)
    return sysdata


def survey(layouts):
    """Measures the conventions of a score on its pages, and sets what depends on them: the pages' stems and barlines, the
    figured bass, the lyrics. `layouts`: {page number: `PageLayout`}, completed. Returns (Conventions, {page number:
    (figured bass, profile its lyrics are read with)}).

    Each convention is measured on every page before it is used on any; they are measured one after the other, as each
    needs the ones before (a row of lyrics, their style)."""
    conv = Conventions()
    for L in layouts.values():
        conv.thin_bars = add(conv.thin_bars, L.thin_bars)
    for L in layouts.values():
        lay_out_lines(L, conv)
        find_jumps(L)
        classify_texts(L, L.P.texts)
        add_music_figures(L)
        style, texts = figure_style(L)
        if style:
            conv.figure_styles[style] += len(texts)
    digits = {}
    for pn, L in layouts.items():
        style, texts = figure_style(L, conv.figure_style)
        digits[pn] = figure_digits(L, texts), style
        conv.figure_depths += figure_depths(L, digits[pn][0])
    figures, words = {}, {}
    for pn, L in layouts.items():
        figures[pn] = figured_bass(L, *digits[pn], conv)
        drop_music_figures(L)
        continue_header(L, L.P.texts)
        words[pn] = style, n, dense = lyric_words(L)
        if dense:
            conv.lyric_styles[style] += n
    styles = {pn: style if style in conv.lyric_styles else conv.lyric_style for pn, (style, _, _) in words.items()}
    rows = {}
    for pn, L in layouts.items():
        mark_lyrics(L, styles[pn])
        rows[pn] = lyric_rows(L, styles[pn])
        conv.lyric_heights += rows[pn][0]
        conv.verse_fonts |= {row[0].font for n, row in verse_rows(L) if n >= 3}
    hyphens = {}
    for pn, L in layouts.items():
        mark_underlay(L, styles[pn], conv)
        drop_far_rows(L, *rows[pn], conv)
        hyphens[pn] = count_hyphens(L)
        conv.hyphens = add(conv.hyphens, hyphens[pn])
        L.lyric_staves = {id(t.staff) for t in L.P.texts if t.kind == 'lyric'}
        L.dynamics = dynamic_votes(L)
        for kind, votes in L.dynamics.items():
            conv.dynamics[kind] += votes
    return conv, {pn: (figures[pn], lyric_convention(L.fnt, hyphens[pn], conv.hyphens)) for pn, L in layouts.items()}


def read_page_systems(L, pageno, log, conv, figures, lfnt):
    """Reads the systems of a surveyed page: ([SystemRead], info: its header, width and extent). It depends on no other page
    but by the score's conventions."""
    P, staves, systems, sp, mus = L.P, L.staves, L.systems, L.sp, L.mus
    texts = P.texts
    hairpins = read_hairpins(P.slants, sp / 4)
    mark_footer(L, texts)
    find_jumps(L, fine=True)
    read_metronome(L, texts)
    mark_boxed(L, texts)
    names_above(L, texts)
    labels = {}
    for t in texts:
        if t.kind == 'label':
            labels.setdefault(id(t.label_staff), []).append(t)
    upper_text_lines(L, texts)
    out, groups = [], []
    for si, system in enumerate(systems):
        msgs = []

        def log_(m):
            msgs.append(m)
            log(m)
        sysdata = read_system(L, si, system, lfnt, texts, labels, figures, hairpins, P.dashed, groups, pageno, conv, log_)
        sysdata.messages = msgs
        out.append(sysdata)
    header = [t for t in texts if t.kind == 'header']
    x0, y0, x1, y1 = kept_extent(staves, mus, texts, sp, P)
    return out, dict(header=header, width=P.width, extent=(x0, printed_y(P, y0), x1, printed_y(P, y1)))


def read_pages(layouts):
    """Reads pages of one score, drawn with one music font: {page number: ([SystemRead], info, warnings)}. `layouts`: {page
    number: `PageLayout` (`lay_out_staves`) or None, a page without staves}."""
    with_staves = {pn: L for pn, L in layouts.items() if L}
    conv, found = survey(with_staves)
    out = {}
    for pn, L in layouts.items():
        msgs = []
        out[pn] = (*read_page_systems(L, pn, msgs.append, conv, *found[pn]), msgs) if L else ([], {}, msgs)
    return out


def parse_page(page, pageno, log, *, fnt):
    """Reads one page by itself, with the conventions it shows alone: ([SystemRead], info)."""
    systems, info, msgs = read_pages({pageno: lay_out_staves(read_page(page, fnt), fnt)})[pageno]
    for m in msgs:
        log(m)
    return systems, info


def assess(systems):
    """Sets the self-assessment of each system of a score, `systems` in order: [(SystemRead, its font profile)]. A side
    channel: never a reason for the reading to fail."""
    meter = None
    for sysdata, fnt in systems:
        try:
            sysdata.assessment, meter = assess_system(sysdata, sysdata.messages, meter)
            sysdata.assessment['links'] = check(sysdata, fnt)  # (not in the total)
        except Exception as e:
            sysdata.assessment = dict(error=f"{type(e).__name__}: {e}", total=None)


def _meter_len(t):
    """Quarters in a measure of the time signature `t` = (x, num, den[, symbol[, printed numerator]]) of
    `StaffRead.times` (num is already the sum of an additive numerator, 2+3+2+3)."""
    return F(t[1] * 4, t[2])


def assess_system(sysdata, msgs, meter=None, tol=1.0):
    """Self-assessment of one system's reading, without any reference: (assessment, meter in force at its
    end). `msgs`: the warnings logged while reading it; `meter`: quarters per measure in force at its start
    (from the earlier systems), None if unknown. The assessment is a dict:
    - 'rhythm': staff measures whose voices don't fit (a voice overfull, or no voice filling the measure
      inside the system; a voice entering or leaving mid-measure is merged as `common.single_voice_runs`
      will); with no meter known yet, staff measures disagreeing with the system's other staves; a measure the staves
      agree has another length than its meter's (`common.agreed_length`) counts once, and the staves that differ from it;
    - 'onsets': events printed at one x on two staves with different onsets (voice 1, filled measures);
    - 'warnings': {category: count}, the warnings' texts without their place and numbers;
    - 'where': [(staff, or 0 for all of them, measure of the system (both from 1), found, expected)] for rhythm and onsets;
    - 'total': lower is better, 0 = nothing to object.
    `parse_page` adds 'links', what `graph.check` finds wrong with the links between symbols: not in the total.
    Local: it reads only this system (and the meter carried from the earlier ones)."""
    def dur(k, o):
        return o.dur if k == 'r' else o[0].dur
    nmeas = max(len(sd.bars) or 1 for sd in sysdata)
    # the meter of each measure of the system: a time signature in it on any staff, else the one before
    meters = []
    for mi in range(nmeas):
        for sd in sysdata:
            st, bars = sd.staff, sd.bars
            a = st.x0 if mi == 0 else (bars[mi - 1] if mi - 1 < len(bars) else None)
            b = bars[mi] if mi < len(bars) else st.x1
            ts = [t for t in sd.times if a is not None and a - 2 <= t[0] < b]
            if ts:
                meter = _meter_len(ts[0])
                break
        meters.append(meter)
    vals = collections.defaultdict(dict)  # measure index -> {staff index: longest voice}
    firsts = collections.defaultdict(dict)  # measure index -> {staff index: (x, onset) of voice 1's events}
    for si_, sd in enumerate(sysdata):
        st, bars = sd.staff, sd.bars
        starts = [st.x0] + bars[:-1] if bars else [st.x0]
        ends = bars if bars else [st.x1]
        items = [('c', ch[0].x, ch) for ch in sd.chords] + [('r', r.x, r) for r in sd.rests]
        for mi, (a, b) in enumerate(zip(starts, ends)):
            ev = sorted((it for it in items if a - 1 <= it[1] < b - 1), key=lambda it: it[1])
            if not ev or (len(ev) == 1 and ev[0][0] == 'r'):
                continue
            moved = {id(o) for _, _, o in (common.lone_voice_run(ev, meters[mi], st.sp) if meters[mi] else [])}
            tot = collections.Counter()
            on = []
            for k, x, o in ev:
                v = 1 if id(o) in moved else common.voice_of(k, o)
                if v == 1:
                    on.append((x, tot[1]))
                tot[v] += dur(k, o)
            vals[mi][si_] = max(tot.values())
            if tot[1] == vals[mi][si_]:
                firsts[mi][si_] = on
    rhythm, where = 0, []
    full = collections.defaultdict(set)  # measure index -> staves whose voice 1 fills the measure
    for mi in range(nmeas):
        v = vals.get(mi, {})
        if not v:
            continue
        m_ = meters[mi]
        if m_ is not None:
            edge = mi == 0 or mi == nmeas - 1
            agree = len(set(v.values())) == 1
            want = m_
            if len(v) > 1 and not (edge and agree and max(v.values()) < m_):
                want = common.agreed_length(list(v.values()), m_) or m_
            if want != m_:  # (the meter, or a barline, is in question: once, not for each staff)
                rhythm += 1
                where.append((0, mi + 1, str(want), str(m_)))
            bad = {s_ for s_, d in v.items() if d > want or (d < want and not (edge and agree))}
        else:
            want = collections.Counter(v.values()).most_common(1)[0][0]
            bad = {s_ for s_, d in v.items() if d != want}
        for s_, d in sorted(v.items()):
            if s_ in bad:
                rhythm += 1
                where.append((s_ + 1, mi + 1, str(d), str(want)))
            elif s_ in firsts[mi]:
                full[mi].add(s_)
    onsets = 0
    for mi, per in firsts.items():
        cs = sorted((x, t, s_) for s_, on in per.items() if s_ in full[mi] for x, t in on)
        bad = [(x1, s1, s2) for (x1, t1, s1), (x2, t2, s2) in zip(cs, cs[1:]) if x2 - x1 <= tol and s1 != s2 and t1 != t2]
        onsets += len(bad)
        where += [(s1 + 1, mi + 1, f"x{x:.0f}", f"staff {s2 + 1}") for x, s1, s2 in bad]
    warnings = collections.Counter(re.sub(r'\d+(\.\d+)?', 'N', m.split(': ', 1)[-1]).split("'")[0].strip()
                                   for m in msgs)
    total = rhythm + onsets + sum(warnings.values())
    return dict(rhythm=rhythm, onsets=onsets, warnings=dict(warnings), where=where, total=total), meter


def page_list(pns):
    """'p3', 'p3-5, p8': the sorted page numbers as a warning names them."""
    runs = []
    for pn in pns:
        if runs and pn == runs[-1][1] + 1:
            runs[-1][1] = pn
        else:
            runs.append([pn, pn])
    return ', '.join(f"p{a}" if a == b else f"p{a}-{b}" for a, b in runs)


def is_scan(page):
    """Whether a page without staves is a picture: images over half of it at least."""
    return sum(abs(pymupdf.Rect(i['bbox']) & page.rect) for i in page.get_image_info()) > 0.5 * abs(page.rect)


NORMAL_SIZES = 3.2, 5.2  # staff spaces, in points, read as they are: those of all the test scores
NORMAL_SIZE = 4.0  # the others are brought to this one


def staff_space(drawn, layouts, fnt):
    """The usual staff space of a score, in points, or None (no noteheads). The staves' own where it agrees with the noteheads,
    0.9 to 1.75 staff spaces wide in every font; on pages of an unusual size staves may be missed, or lines taken for staves."""
    widths = [g.bbox[2] - g.bbox[0] for P in drawn.values() for g in P.symbols if g.c in fnt.NOTEHEADS]
    if not widths:
        return None
    width, sps = statistics.median(widths), [L.sp for L in layouts.values() if L]
    sp = statistics.median(sps) if sps else 0
    return sp if 0.85 * sp < width < 1.9 * sp else width / 1.3


def lay_out_score(src, fnt):
    """(the PDF `src`, {page number: PageLayout or None}, scale): the PDF with its pages enlarged or reduced `scale` times when
    its staves are of an unusual size: many distances are in points, right at the usual sizes."""
    original = doc = pymupdf.open(src)
    scale = 1
    for _ in range(3):  # (the first measure may be a rough one)
        drawn = {pn: read_page(doc[pn - 1], fnt) for pn in range(1, len(doc) + 1)}
        layouts = {pn: lay_out_staves(P, fnt) for pn, P in drawn.items()}
        sp = staff_space(drawn, layouts, fnt)
        if sp is None or NORMAL_SIZES[0] <= sp <= NORMAL_SIZES[1]:
            break
        scale *= NORMAL_SIZE / sp
        doc = resize(original, scale)
    return doc, layouts, scale


def read_score(doc, src, fnt, p0, p1, layouts):
    """Reads the PDF `doc` (the file `src`) with the font profile `fnt`: the `Reading` from which the score is written. All its
    pages are read; `p0`, `p1`: those asked for, the only ones warned about. `layouts`: see `lay_out_score`."""
    from . import fonts  # (here: the font modules import this one)
    from .fonts import shapes
    logs = common.Log()
    allsys = []
    header = None
    # staves without any music on some pages only: pages from another program, their music font not the document's (a
    # document without any music is the caller's: see `read_by_shapes`); a font renumbered by a PDF printer is read by its
    # glyphs' shapes. Such pages follow their own conventions
    by_shape = {}  # {page: its font's family}
    if any(L and L.has_music() for L in layouts.values()):
        for pn in [pn for pn, L in layouts.items() if L and not L.has_music()]:
            got = shapes.decode_page(doc, doc[pn - 1])
            if got:
                by_shape[pn], placed = got
                font = fonts.family(by_shape[pn]).font
                own = profile(fnt, PLACED={pn - 1: placed},
                              **{a: getattr(font, a) for a in fonts.generic.FONT_ATTRS if hasattr(font, a)})
                layouts[pn] = lay_out_staves(read_page(doc[pn - 1], own), own)
    pages = {}
    for family in (None, *dict.fromkeys(by_shape.values())):
        pages.update(read_pages({pn: L for pn, L in layouts.items() if by_shape.get(pn) == family}))
    assess([(sy, layouts[pn].fnt) for pn in sorted(pages) for sy in pages[pn][0]])

    def silent():
        return [pn for pn, (sy, _, _) in pages.items()
                if sy and not any(sd.chords or sd.rests for s_ in sy for sd in s_)]
    for family in dict.fromkeys(by_shape.values()):
        logs.append(f"{page_list(sorted(pn for pn, f in by_shape.items() if f == family))}: another music font, renumbered by the "
                    f"PDF printer; read by its glyphs' shapes as {family}")
    empty = silent()
    if empty and any(sy for pn, (sy, _, _) in pages.items() if pn not in empty):
        # (staves whose notes are drawn as pictures or outlines: read, they would be empty measures)
        for pn in empty:
            pages[pn] = ([], {}, [])
        if [pn for pn in empty if p0 <= pn <= p1]:
            logs.append(f"{page_list([pn for pn in empty if p0 <= pn <= p1])}: staves whose notes are in no font "
                        f"(pictures or outlines), not read (their music is missing)")
    first = next((pn for pn in pages if pages[pn][0]), None)
    scans = [pn for pn in pages if first and pn > first and p0 <= pn <= p1 and pn not in empty
             and not pages[pn][0] and is_scan(doc[pn - 1])]
    if scans:
        logs.append(f"{page_list(scans)}: scanned images, not read (their music is missing)")
    for pn in range(1, len(doc) + 1):
        sy, inf, msgs = pages[pn]
        if p0 <= pn <= p1:
            for m in msgs:
                logs.append(m)
        if sy and not allsys:
            header = inf.get('header', [])  # the first page with music (page 1 may be a title page)
            first_music = pn
        allsys += sy
    if not allsys:
        raise common.UnsupportedPDF(f"{src}: no staves found")
    names, abbrevs = assign_parts(allsys, logs.append)
    fill_hidden(allsys, len(names))
    braces = braced_parts(allsys, len(names))
    groups = part_groups(allsys, len(names))
    parts = build(allsys, logs.append, nparts=len(names))
    if not any(m.events for ms in parts for m in ms):
        raise common.UnsupportedPDF(f"{src}: staves found but no notes or rests: its music font is not "
                                    f"read (unknown, or re-encoded by the PDF printer)")
    common.fill_unmetered(parts)
    common.measured_symbols(parts)
    single_voice_runs(parts)
    common.carry_over(parts)
    common.voices_by_rhythm(parts)
    voices.take_from_next_staff(parts, braces)
    voices.repair(parts)
    fix_ties(parts)
    resolve_open_arcs(parts)
    link_hyphens(parts)
    return Reading(layouts, pages, allsys, parts, names, abbrevs, braces, groups, header or [], first_music, logs)


def convert(src, dst, first_page=None, last_page=None, *, fnt):
    """Convert PDF `src` to MusicXML `dst` with the font profile `fnt`. Returns the list of warnings.
    The whole score is always read (time signature, part names and ties come from earlier pages);
    only the measures of the requested pages are written."""
    doc, layouts, scale = lay_out_score(src, fnt)
    p0, p1 = first_page or 1, last_page or len(doc)
    r = read_score(doc, src, fnt, p0, p1, layouts)
    pages, allsys, parts, names, first_music, logs = r.pages, r.systems, r.parts, r.names, r.first_music, r.warnings
    if (p0, p1) != (1, len(doc)):
        for ms in parts:
            ms[:] = [m for m in ms if p0 <= m.page <= p1]
            if ms and not ms[0].time:
                ms[0].time = ms[0].meter
    info = read_header(r.header, doc[0].rect.width)
    if not info.get('title') and first_music > 1:
        title = title_page(doc, first_music - 1)
        if title:
            info['title'] = title
    unnamed = len(names) == 1 and not any(sd.label for sy in allsys for sd in sy)
    score = make_score(parts, info.get('title', ''), logs.append, names, r.abbrevs, r.braces, r.groups)
    if unnamed:
        # (a single part without a label, an instrumental part: no name, not "Part 1"; warnings still name it so)
        score.parts[0].name = score.parts[0].abbrev = None
    logs.geometry = common.geometry(allsys, parts, names) | {'scale': scale}
    # the self-assessment of each system (see assess_system): not warnings, a side channel
    logs.assessment = [(f"p{sy[0].page} s{sy[0].sysno}", sy.assessment) for sy in allsys
                       if sy.assessment is not None]
    sps = sorted(sd.staff.sp for sy in allsys for sd in sy)
    # page margins from what is kept of the pages with music, all of them (MusicXML's margins hold for every page:
    # the first one may end high, over footnotes; a title page's margins would be those of its text)
    ext = [pages[pn][1]['extent'] for pn in pages if pages[pn][0] and pages[pn][1].get('extent')]
    ext = (min(e[0] for e in ext), min(e[1] for e in ext), max(e[2] for e in ext), max(e[3] for e in ext)) \
        if ext else None
    logs.append(f"header: {info}")
    page = page_layout(doc[allsys[0][0].page - 1], sps[len(sps) // 2], ext)
    page = {k: tuple(x / scale for x in v) if isinstance(v, tuple) else v / scale for k, v in page.items()}
    musicxml.save(dst, musicxml.score_xml(score, info, page))
    return logs
