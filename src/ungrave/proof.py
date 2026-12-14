"""Proof PDF: each source page with the conversion's warnings marked on it, next to the result
rendered by verovio, and the page's warnings listed below. Rendered pages are paired with source
pages by their measures (a title page has none), not by position.

Verovio's SVG is turned into PDF by MuPDF, which ignores its CSS and needs fixes: the inner <svg>
gets an explicit size (MuPDF doesn't size it from its parent), stroked paths and polylines (hairpins)
an explicit colour, and the placeholder groups (a dot each, hidden by CSS) are dropped.
"""
import collections
import os
import re

import pymupdf

from . import musicxml

RED = (0.85, 0.1, 0.1)
GREY = (0.6, 0.6, 0.6)
GAP = 24  # pt between the source page and the rendering
FOOT = 10  # pt per line of the warnings list
MEASURE = re.compile(r'p(\d+) s(\d+) (.+?) m(\d+): ')
RUN = re.compile(r'p\d+ s\d+ (.+?) m(\d+)(?:-(\d+))?: ')  # of several measures, or of all the parts together
ALL_PARTS = ('all parts', 'most parts')
SYSTEM = re.compile(r'p(\d+) s(\d+): ')
XPOS = re.compile(r'\barc (\d+)-(\d+)|\bx(\d+)')
# SMuFL metronome notes (as verovio writes them) -> Unicode musical symbols (MuPDF's Noto Music has them)
MET_UNICODE = {'\ueca0': '\U0001D15C', '\ueca2': '\U0001D15D', '\ueca3': '\U0001D15E', '\ueca4': '\U0001D15E',
               '\ueca5': '\U0001D15F', '\ueca6': '\U0001D15F', '\ueca7': '\U0001D160', '\ueca8': '\U0001D160',
               '\ueca9': '\U0001D161', '\uecaa': '\U0001D161', '\uecab': '\U0001D162', '\uecac': '\U0001D162',
               '\uecb7': '.', '\uecb6': ' ', ' ': ''}
# SMuFL figured-bass accidentals (verovio's figures) -> Unicode accidentals
FIGBASS_UNICODE = {'\uea63': '\U0001D12B', '\uea64': '\u266d', '\uea65': '\u266e', '\uea66': '\u266f',
                   '\uea67': '\U0001D12A'}


class Pages:
    """The rendered pages, each made a PDF document of one page when first asked for (`pages[j]`): a score that hides
    staves is rendered in two ways, and only one page of the two is used."""

    def __init__(self, svgs, aspect):
        self.svgs, self.aspect, self.made = svgs, aspect, {}

    def __len__(self):
        return len(self.svgs)

    def __getitem__(self, j):
        if j not in self.made:
            self.made[j] = svg_page(self.svgs[j], self.aspect)
            self.svgs[j] = None
        return self.made[j]


def render_pages(xml, hide_empty=False, aspect=None):
    """The MusicXML text rendered by verovio: (`Pages`, one document per rendered page; the number of
    each page's first measure, None for a page without one; the number of staves printed on each page,
    over its systems). The source's breaks are followed when the
    file has them. `hide_empty`: leave out the staves that are empty in a system, as a score that hides
    staves does (verovio ignores MusicXML's and MEI's per-staff visibility, but condenses a score
    marked `optimize` in MEI: so the file goes through MEI). `aspect`: page height / width of the
    source: pages get that shape and their systems and staves are spread over it, as in the source
    (else each page is as tall as its content)."""
    import verovio
    try:
        verovio.enableLog(verovio.LOG_OFF)  # its messages are about its own reading of the file
    except AttributeError:
        pass
    tk = verovio.toolkit()
    options = {'breaks': 'encoded' if '<print new-' in xml else 'auto', 'adjustPageHeight': True,
               'footer': 'none', 'svgViewBox': True, 'svgAdditionalAttribute': ['measure@n'],
               'condense': 'none',  # verovio's default hides empty staves after the first page
               'minLastJustification': 0}  # the last system fills the width, as in the source
    tk.setOptions(options)
    tk.loadData(xml)
    if hide_empty:
        mei = re.sub(r'<scoreDef\b', '<scoreDef optimize="true"', tk.getMEI(), count=1)
        tk = verovio.toolkit()
        tk.setOptions(dict(options, condense='encoded', condenseFirstPage=True))
        tk.loadData(mei)
    if aspect:
        # pages of the source's shape, or taller when the content needs it (else verovio cuts it)
        tall = max(float(re.match(r'<svg viewBox="0 0 \S+ (\S+)"', tk.renderToSVG(n)).group(1))
                   for n in range(1, tk.getPageCount() + 1))
        tk.setOptions({'adjustPageHeight': False, 'pageWidth': 2100, 'justifyVertically': True,
                       'pageHeight': max(round(2100 * aspect), round(tall))})
        tk.redoLayout()
    svgs, firsts, staves = [], [], []
    for n in range(1, tk.getPageCount() + 1):
        svg = tk.renderToSVG(n)
        # a staff group per staff and measure: count those of each system's first measure
        staves.append(sum(len(re.findall(r'<g\b[^>]*\bclass="staff"', s_.split('class="measure"')[1]
                                         .split('class="measure"')[0]))
                          for s_ in svg.split('class="system"')[1:] if 'class="measure"' in s_))
        first = re.search(r'<g\b[^>]*\bclass="measure"[^>]*>', svg)
        firsts.append(re.search(r'data-n="([^"]*)"', first.group(0)).group(1)
                      if first and 'data-n=' in first.group(0) else None)
        svgs.append(svg)
    return Pages(svgs, aspect), firsts, staves


def svg_page(svg, aspect):
    """One page rendered by verovio (SVG text) as a PDF document; `aspect`: see `render_pages`."""
    w, h = re.match(r'<svg viewBox="0 0 (\S+) (\S+)"', svg).groups()
    svg = svg.replace('<svg class="definition-scale"', f'<svg width="{w}" height="{h}" class="definition-scale"', 1)
    svg = re.sub(r'<(path|polyline) (?![^>]*\bstroke=)([^>]*\bstroke-width=)', r'<\1 stroke="black" \2', svg)
    svg = re.sub(r'<g\b[^>]*\bclass="[^"]*\bplaceholder\b[^"]*"[^>]*>\s*<ellipse\b[^>]*/>\s*</g>', '', svg)
    # metronome notes are characters of verovio's music font, which MuPDF lacks: Unicode notes instead
    svg = re.sub(r'<tspan font-family="[^"]*" font-size="([\d.]+)px">([\ueca0-\uecbf ]+)</tspan>',
                 lambda mo: '<tspan font-size="%dpx">%s</tspan>' % (
                     round(float(mo.group(1)) * 0.6), ''.join(MET_UNICODE.get(c, '') for c in mo.group(2))), svg)
    # so are the accidentals of figured bass
    svg = re.sub(r'<tspan font-family="[^"]*" font-size="([\d.]+)px">([\uea63-\uea67]+)</tspan>',
                 lambda mo: '<tspan font-size="%dpx">%s</tspan>' % (
                     round(float(mo.group(1)) * 0.6), ''.join(FIGBASS_UNICODE[c] for c in mo.group(2))), svg)
    page = pymupdf.open('pdf', pymupdf.open(stream=svg.encode(), filetype='svg').convert_to_pdf())
    if aspect:
        # all pages are as tall as the tallest content: one that needs less (vertical justification
        # is limited) is cut to its content, as far as the source's shape
        pg = page[0]
        boxes = [pymupdf.Rect(b) for kind, b in pg.get_bboxlog() if kind.startswith(('fill', 'stroke'))]
        if boxes:
            top, bottom = min(r.y0 for r in boxes), max(r.y1 for r in boxes)
            h_ = max(pg.rect.width * aspect, bottom + max(top, 0))
            if h_ < pg.rect.height - 1:
                pg.set_cropbox(pymupdf.Rect(0, 0, pg.rect.width, h_))
    return page


def system_marks_on_top(xml, geo):
    """Tempo marks (and their words) of the top part, moved to the top part that is printed in their
    measure: verovio leaves them out with a hidden staff, where a notation program shows them on the top
    visible staff. Parts are matched to `geo` by name, measures by position."""
    names = re.findall(r'<part-name[^>]*>([^<]*)</part-name>', xml)
    chunks = re.split(r'(?=<part id=)', xml)
    head, parts = chunks[0], chunks[1:]
    if len(parts) < 2 or len(names) != len(parts):
        return xml
    split = [re.split(r'(?=<measure\b)', p) for p in parts]
    mark = re.compile(r'\s*<direction\b(?:(?!</direction>).)*?</direction>', re.S)
    for k in range(1, len(split[0])):
        if (names[0], k) in geo['measures']:
            continue
        moving = [d for d in mark.findall(split[0][k]) if '<metronome' in d or 'system="only-top"' in d]
        top = next((i for i in range(1, len(parts)) if (names[i], k) in geo['measures'] and k < len(split[i])), None)
        if not moving or top is None:
            continue
        for d in moving:
            split[0][k] = split[0][k].replace(d, '', 1)
        mo = re.match(r'<measure\b[^>]*>', split[top][k])
        split[top][k] = split[top][k][:mo.end()] + ''.join(moving) + split[top][k][mo.end():]
    return head + ''.join(''.join(s) for s in split)


def source_pages(xml, firsts, geo, p0):
    """{source page: [rendered page indices]}: each rendered page goes with the source page of its
    first measure (measures are matched by their order in the file, which `geo` numbers from 1)."""
    part = xml.split('<part id=', 2)[1] if '<part id=' in xml else ''
    order = {n: k for k, n in enumerate(re.findall(r'<measure\b[^>]*\bnumber="([^"]*)"', part), 1)}
    page_of = {mn: pg for (_, mn), places in geo['measures'].items() for pg, _ in places}
    pages = collections.defaultdict(list)
    last = p0
    for i, first in enumerate(firsts):
        last = page_of.get(order.get(first), last)
        pages[last].append(i)
    return pages


def locate_run(name, a, b, geo):
    """[(page, box)] of the measures `a` to `b` of a part, or of all of them (`ALL_PARTS`): a box per system."""
    out = []
    for mn in range(a, b + 1):
        here = [p for (part, k), places in geo['measures'].items() if k == mn and (part == name or name in ALL_PARTS)
                for p in places]
        for pg in sorted({pg for pg, _ in here}):
            xa, ya, xb, yb = zip(*(box for p, box in here if p == pg))
            box = (min(xa), min(ya), max(xb), max(yb))
            if out and out[-1][0] == pg and out[-1][1][1] < box[3] and box[1] < out[-1][1][3]:  # (the same system)
                last = out.pop()[1]
                box = (min(last[0], box[0]), min(last[1], box[1]), max(last[2], box[2]), max(last[3], box[3]))
            out.append((pg, box))
    return out


def locate(warning, geo):
    """[(page, box)] where `warning` is printed (box: x0, y0, x1, y1 in points of the source), [] if unknown."""
    scale = geo.get('scale', 1)  # (of the pages as they were read: `vector.lay_out_score`)
    return [(page, tuple(v / scale for v in box)) for page, box in locate_as_read(warning, geo)]


def locate_as_read(warning, geo):
    m = RUN.match(warning)
    if m and (m.group(3) or m.group(1) in ALL_PARTS):
        run = locate_run(m.group(1), int(m.group(2)), int(m.group(3) or m.group(2)), geo)
        if run:
            return run
    m = MEASURE.match(warning)
    if m and (m.group(3), int(m.group(4))) in geo['measures']:
        return geo['measures'][(m.group(3), int(m.group(4)))]
    m = SYSTEM.match(warning) or MEASURE.match(warning)
    if not m or (int(m.group(1)), int(m.group(2))) not in geo['systems']:
        return []
    page = int(m.group(1))
    x0, y0, x1, y1 = geo['systems'][(page, int(m.group(2)))]
    x = XPOS.search(warning[m.end():])
    if x:  # a place in the system: an x position, or an arc's extent
        a, b = (int(x.group(1)), int(x.group(2))) if x.group(1) else (int(x.group(3)), int(x.group(3)))
        x0, x1 = a - 6, b + 6
    return [(page, (x0, y0, x1, y1))]


def make_proof(src, result, warnings, dst, first_page=None, last_page=None):
    """Write the proof PDF `dst` for the conversion of `src` (PDF) into `result` (MusicXML or .mxl)."""
    doc = pymupdf.open(src)
    p0, p1 = first_page or 1, last_page or len(doc)
    geo = getattr(warnings, 'geometry', None) or {'systems': {}, 'measures': {}, 'hides_staves': False}
    marks = {}  # page -> [(number, text, [boxes])]
    other = []
    n = 0
    count, seen = collections.Counter(warnings), collections.Counter()
    for w in warnings:
        if w.startswith('header:'):
            continue
        n += 1
        places = locate(w, geo)
        if MEASURE.match(w) and len(places) == count[w] > 1:
            places = [places[seen[w]]]  # a braced part: the same warning once per staff, in order
        seen[w] += 1
        for page in sorted({pg for pg, _ in places}) or [None]:
            if page is None:
                other.append((n, w, []))
            else:
                marks.setdefault(page, []).append((n, w, [b for pg, b in places if pg == page]))
    xml = musicxml.read(result)
    # a score that hides staves may still print empty ones: it is rendered both ways (empty staves
    # hidden first), and each page uses the rendering printing the number of staves closest to its own
    # the rendering's pages get the shape of the source's first page with music
    first = min((pg for pg, _ in geo['systems']), default=p0)
    shape = doc[first - 1].rect.height / doc[first - 1].rect.width
    printed = collections.defaultdict(set)
    for places in geo['measures'].values():
        for pg, box in places:
            printed[pg].add(round(box[3]))

    def misses(v):
        # how far a rendering's staff count is from the source's, on a page
        return lambda pno: abs(sum(v[2][j] for j in v[1].get(pno, [])) - len(printed[pno]))
    variants = []
    for hide in ([True, False] if geo['hides_staves'] else [False]):
        if variants and not any(misses(variants[0])(pno) for pno in range(p0, p1 + 1)):
            break  # (every page as printed with empty staves hidden: the other rendering can't be chosen)
        rendered, firsts, staves = render_pages(system_marks_on_top(xml, geo) if hide else xml,
                                                hide_empty=hide, aspect=shape)
        variants.append((rendered, source_pages(xml, firsts, geo, p0), staves))
    out = pymupdf.open()
    for i, pno in enumerate(range(p0, p1 + 1)):
        sp = doc[pno - 1]
        W, H = sp.rect.width, sp.rect.height
        items = marks.get(pno, []) + (other if i == 0 else [])
        page = out.new_page(width=2 * W + GAP, height=H + (len(items) + 1) * FOOT if items else H)
        page.show_pdf_page(pymupdf.Rect(0, 0, W, H), doc, pno - 1)
        for num, _, boxes in marks.get(pno, []):
            for x0, y0, x1, y1 in boxes:
                pad = min((y1 - y0) / 4, 6)  # a staff space for a staff
                r = pymupdf.Rect(x0 - 2, y0 - pad, x1 + 2, y1 + pad)
                page.draw_rect(r, color=RED, fill=RED, fill_opacity=0.12, width=1)
                page.insert_text((r.x0 + 1, r.y0 - 2), str(num), fontsize=8, color=RED)
        # the rendered pages of this source page, one under the other, scaled to fit beside it
        rendered, paired, staves = min(variants, key=lambda v: misses(v)(pno))
        mine = [rendered[j][0].rect for j in paired.get(pno, [])]
        if mine:
            k = min(W / max(r.width for r in mine), H / sum(r.height for r in mine))
            y = 0
            for j, rr in zip(paired[pno], mine):
                page.show_pdf_page(pymupdf.Rect(W + GAP, y, W + GAP + rr.width * k, y + rr.height * k), rendered[j], 0)
                y += rr.height * k
        else:
            page.insert_text((W + GAP + 20, 40), "(no music read on this page)", fontsize=10, color=GREY)
        page.draw_line((W + GAP / 2, 0), (W + GAP / 2, H), color=GREY, width=0.5)
        maxc = int((2 * W + GAP - 40) / 4.2)
        for j, (num, text, _) in enumerate(items):
            text = f"{num}. {text}"
            page.insert_text((20, H + (j + 1) * FOOT), text if len(text) <= maxc else text[:maxc - 1] + '…',
                             fontsize=7.5, color=RED)
    out.set_metadata({'creator': 'ungrave', 'title': f'Proof of {os.path.basename(str(src))}'})
    out.save(dst, garbage=3, deflate=True)
