"""Development tool: what a PDF's fonts hold, what ungrave reads of them, and how to fill the gaps.

- `survey(pdf)`: every font and character of the PDF, with its meaning in the profile ungrave reads the PDF
  with (or UNKNOWN), the glyph name the font gives it, what that name means in SMuFL, geometry hints
  (on a staff line/space, at a stem end, left of a notehead...) and a guess from those.
- `snippet(survey)`: the lines to add to the glyph data files (`fonts/data/*.toml`), grouped by file and
  section, guesses filled in.
- `context_sheet(survey, out)`: a PDF showing each unknown character in context, cropped from the source
  pages as vectors (no rasterization), the glyph boxed in red.
- `diagnose(pdf)`: for a PDF no font family reads, a strategy: which font holds the music, whether its glyph
  names, a known family's layout, or only geometry can tell its characters, and what to create where.

- `write_todo` / `wizard`: record the characters in the data file as [todo] entries (see `fonts.tables`):
  pre-filled with the guesses, or one by one, asking role and value from menus (no character to type).
- `set_font`: make an unread font a family of its own, read with no Python: a [font] section (`font_guess`,
  confirmed by `ask_font` in the wizard).

Command line: `ungrave-glyphs score.pdf [--sheet s.pdf] [--write [FILE]] [--wizard]` (`main`; also
`scripts/glyphs.py`). Nothing here is used by the conversion.
"""
import collections
import dataclasses
import json
import re

import pymupdf

from . import vector
from .fonts import names, outlines, shapes, tables

# the data file holding each backend's glyph tables
BACKEND_FILE = {'musescore': 'smufl', 'finale': 'maestro', 'sibelius': 'opus', 'capella': 'capella',
                'lilypond': 'smufl', 'encore': 'sonata'}
HINTS = ('in staff', 'above', 'below', 'on grid', 'staff start', 'stem end', 'left of head', 'right of head',
         'small', 'head-sized', 'tall', 'hollow', 'hangs', 'sits', 'stem up', 'stem down', 'x-shaped')


@dataclasses.dataclass
class Occ:
    page: int
    x: float
    y: float
    bbox: tuple
    size: float
    hints: frozenset = frozenset()
    ink: tuple = None       # (x0, y0, x1, y1) of what the glyph draws (from the font program), None: unknown
    outline: object = None  # fonts.outlines.Outline: the glyph's contours on the page
    sp: float = None        # staff space of the nearest staff (None: no staff nearby)

    @property
    def box(self):
        """The glyph's ink if known, else its text box (as tall as a line of the font)."""
        return self.ink or self.bbox


@dataclasses.dataclass
class Char:
    font: str           # font name without subset prefix
    raw: str            # the character as the PDF gives it
    decoded: str        # after the profile's `decode`
    role: tuple = None  # (role, value) in the profile, None: unknown
    name: str = None    # glyph name in the font (meaningful ones only)
    smufl: tuple = None  # (SMuFL name, description) of the decoded character or of the name
    guess: tuple = None  # (role, value, why)
    occ: list = dataclasses.field(default_factory=list)

    @property
    def count(self):
        return len(self.occ)

    def share(self, hint):
        return sum(hint in o.hints for o in self.occ) / max(1, len(self.occ))

    def hint_text(self, cut=0.3):
        return ', '.join(f"{h} {self.share(h):.0%}" for h in HINTS if self.share(h) >= cut)

    def ink_size(self):
        """(width, height) of the glyph's ink in staff spaces (median over its occurrences), or None."""
        ws = sorted((o.ink[2] - o.ink[0]) / (o.sp or max(1.0, o.size / 4)) for o in self.occ if o.ink)
        hs = sorted((o.ink[3] - o.ink[1]) / (o.sp or max(1.0, o.size / 4)) for o in self.occ if o.ink)
        return (ws[len(ws) // 2], hs[len(hs) // 2]) if ws else None

    def ink_text(self):
        s = self.ink_size()
        return f"ink {s[0]:.1f} x {s[1]:.1f} sp" if s else ''

    @property
    def label(self):
        c = self.raw
        s = f"U+{ord(c):04X}" if len(c) == 1 else repr(c)
        if self.decoded != self.raw:
            d = self.decoded
            s += f" -> {tables.key(d) if len(d) == 1 else d!r}"
        elif len(c) == 1 and c.isprintable() and not c.isspace() and not 0xE000 <= ord(c) <= 0xF8FF:
            s += f" '{c}'"
        return s


@dataclasses.dataclass
class Font:
    name: str
    full: str
    kind: str = ''       # Type1, TrueType, Type3...
    usage: str = 'text'  # 'music' (read as music symbols by the profile) or 'text'
    bitmap: bool = False  # Type3 glyphs drawn as images
    chars: dict = dataclasses.field(default_factory=dict)

    @property
    def count(self):
        return sum(c.count for c in self.chars.values())

    def share(self, hint):
        n = self.count
        return sum(sum(hint in o.hints for o in c.occ) for c in self.chars.values()) / max(1, n)


@dataclasses.dataclass
class Survey:
    pdf: str
    backend: str = None
    fnt: object = None
    file: str = None     # the data file of the profile's tables
    fonts: dict = dataclasses.field(default_factory=dict)
    staves: int = 0
    pages: tuple = ()
    images: float = 0    # largest share of a page covered by an image

    def unknown(self, fonts=None):
        """The characters of the music fonts (or `fonts`) the profile doesn't read, most frequent first."""
        fs = [f for f in self.fonts.values() if (f.name in fonts if fonts else f.usage == 'music')]
        return sorted((c for f in fs for c in f.chars.values() if c.role is None and c.raw.strip()),
                      key=lambda c: -c.count)


# ---------- SMuFL names -> roles ----------

_DUR = {'DoubleWhole': 8, 'Whole': 4, 'Half': 2, 'Quarter': 1, '8th': '1/2', '16th': '1/4', '32nd': '1/8',
        '64th': '1/16', '128th': '1/32'}
_FLAG = {'8th': 1, '16th': 2, '32nd': 3, '64th': 4, '128th': 5}
_SMUFL_ROLES = [
    (r'^notehead(Black|Half|Whole|DoubleWhole)$', 'notehead',
     lambda m: {'Black': 'black', 'Half': 'half', 'Whole': 'whole', 'DoubleWhole': 'breve'}[m[1]]),
    # other shapes: the kind, then the shape as MusicXML names it (one it lacks: the kind alone)
    (r'^notehead(X|Plus|CircleX|Square|TriangleUp|TriangleDown|TriangleRoundDown|TriangleLeft|Diamond|Slash\w*?|'
     r'TriangleRight|Moon)(Black|Half|White|Whole|DoubleWhole)(?:Wide|Old)?$', 'notehead',
     lambda m: ' '.join(filter(None, (
         {'Black': 'black', 'Half': 'half', 'White': 'half', 'Whole': 'whole', 'DoubleWhole': 'breve'}[m[2]],
         {'X': 'x', 'Plus': 'cross', 'CircleX': 'circle-x', 'Square': 'square', 'TriangleUp': 'triangle',
          'TriangleDown': 'inverted triangle', 'TriangleRoundDown': 'inverted triangle',
          'TriangleLeft': 'left triangle', 'Diamond': 'diamond'}.get(m[1], 'slash' if m[1].startswith('Slash')
                                                                       else None))))),
    (r'^noteheadSlash(Horizontal|Vertical)Ends$', 'notehead', lambda m: 'black slash'),
    (r'^unpitchedPercussionClef\d$', 'clef', lambda m: 'percussion'),
    (r'^rest(DoubleWhole|Whole|Half|Quarter|8th|16th|32nd|64th|128th)$', 'rest', lambda m: _DUR[m[1]]),
    (r'^accidental(Flat|Natural|Sharp|DoubleSharp|DoubleFlat)$', 'accidental',
     lambda m: {'Flat': -1, 'Natural': 0, 'Sharp': 1, 'DoubleSharp': 2, 'DoubleFlat': -2}[m[1]]),
    (r'^accidentalParens(Left|Right)$', 'symbol', lambda m: 'acc_paren'),
    (r'^gClef$', 'clef', lambda m: 'treble'), (r'^gClef8vb$', 'clef', lambda m: 'treble8'),
    (r'^gClef8va$', 'clef', lambda m: 'treble8va'), (r'^gClef15ma$', 'clef', lambda m: 'treble15ma'), (r'^fClef$', 'clef', lambda m: 'bass'),
    (r'^fClef8vb$', 'clef', lambda m: 'bass8'), (r'^cClef$', 'clef', lambda m: 'c'),
    (r'^[gfc]Clef', 'clef', lambda m: None),
    (r'^timeSig(\d)$', 'time_digit', lambda m: int(m[1])),
    (r'^tremolo([1-5])$', 'tremolo', lambda m: int(m[1])),
    (r'^timeSigCommon$', 'time_symbol', lambda m: (4, 4, 'common')),
    (r'^timeSigCutCommon$', 'time_symbol', lambda m: (2, 2, 'cut')),
    (r'^timeSigPlus(Small)?$', 'symbol', lambda m: 'time_plus'),
    (r'^flag(8th|16th|32nd|64th|128th)(Up|Down)$', 'flag', lambda m: _FLAG[m[1]]),
    (r'^tuplet(\d)$', 'tuplet_digit', lambda m: int(m[1])),
    (r'^artic(Accent|Staccato|Tenuto|Staccatissimo|Marcato)(Above|Below)$', 'articulation',
     lambda m: m[1].lower()),
    (r'^fermata\w*Below$', 'articulation', lambda m: 'fermata-below'),
    (r'^fermata', 'articulation', lambda m: 'fermata'),
    (r'^breathMark', 'articulation', lambda m: 'breath'),
    (r'^caesura(SingleStroke)?$', 'articulation', lambda m: 'caesura-single' if m[1] else 'caesura'),
    (r'^ornamentTrill$', 'articulation', lambda m: 'trill'),
    (r'^ornamentMordent$', 'articulation', lambda m: 'mordent'),
    (r'^ornamentShortTrill$', 'articulation', lambda m: 'inverted-mordent'),
    (r'^ornamentTurn$', 'articulation', lambda m: 'turn'),
    (r'^ornamentTurnInverted$', 'articulation', lambda m: 'inverted-turn'),
    (r'^stringsUpBow', 'articulation', lambda m: 'up-bow'),
    (r'^stringsDownBow', 'articulation', lambda m: 'down-bow'),
    (r'^stringsHarmonic$', 'articulation', lambda m: 'harmonic'),
    (r'^wiggleArpeggiato(Up|Down)$', 'articulation', lambda m: 'arpeggio'),
    (r'^dynamic', 'dynamic', lambda m: None),
    (r'^note(Half|Quarter)(Up|Down)$', 'note',
     lambda m: ({'Half': 'half', 'Quarter': 'black'}[m[1]], m[2].lower())),
    (r'^metNote(DoubleWhole|Whole|Half|Quarter|8th|16th)', 'metronome_note',
     lambda m: {'DoubleWhole': 'breve', 'Whole': 'whole', 'Half': 'half', 'Quarter': 'quarter', '8th': 'eighth',
                '16th': '16th'}[m[1]]),
    (r'^metAugmentationDot$', 'symbol', lambda m: 'met_dot'),
    (r'^augmentationDot$', 'symbol', lambda m: 'dot'),
    (r'^brace$', 'symbol', lambda m: 'brace'),
    (r'^bracket(Top|Bottom)$', 'symbol', lambda m: 'bracket_ends'),
]


def smufl_role(name):
    """(role, value or None) a SMuFL glyph name stands for in ungrave's tables, or None (nothing ungrave reads:
    an ornament, a clef it doesn't know...)."""
    for pat, role, val in _SMUFL_ROLES:
        m = re.match(pat, name)
        if m:
            return role, val(m)
    return None


# ---------- reading ----------

def _bitmap_type3(doc, xref):
    """Whether a Type3 font draws its glyphs as images (a bitmap font: rasterized music)."""
    kind, procs = doc.xref_get_key(xref, 'CharProcs')
    if kind == 'xref':
        procs = doc.xref_object(int(procs.split()[0]))
    refs = re.findall(r'(\d+) 0 R', procs or '')[:5]
    for r in refs:
        try:
            st = doc.xref_stream(int(r)) or b''
        except Exception:
            continue
        if re.search(rb'\bBI\b|\bDo\b', st):
            return True
    return False


def _fonts_of(doc, pages):
    out = {}
    for pn in pages:
        for xref, ext, kind, name, _, _ in doc[pn - 1].get_fonts():
            short = name.split('+')[-1]
            if short not in out:
                out[short] = Font(short, name, kind, bitmap=kind == 'Type3' and _bitmap_type3(doc, xref))
    return out


def _nearest_staff(staves, y):
    best = None
    for st in staves:
        d = st.dist(y)
        if d < 3 * st.sp and (best is None or d < best[0]):
            best = (d, st)
    return best and best[1]


def x_shaped(ops):
    """Whether an outline is a cross of two diagonal strokes (an x notehead): ink in the four corners and the
    centre of its box, none at the middle of its four sides (a round or diamond head is the reverse)."""
    sig = shapes.signature(ops) if ops else None
    if sig is None:
        return False
    n = shapes.GRID
    bits = bin(int(sig[4], 16))[2:].zfill(n * n)

    def ink(r, c):
        # (a 3x3 patch of cells: strokes are thin)
        r, c = round(r * (n - 1)), round(c * (n - 1))
        return any(bits[i * n + j] == '1' for i in range(max(0, r - 1), min(n, r + 2))
                   for j in range(max(0, c - 1), min(n, c + 2)))
    corners = all(ink(r, c) for r in (0, 1) for c in (0, 1))
    sides = any(bits[round(r * (n - 1)) * n + round(c * (n - 1))] == '1'
                for r, c in ((0, 0.5), (1, 0.5), (0.5, 0), (0.5, 1)))
    return corners and ink(0.5, 0.5) and not sides


def _hints(x, y, bbox, staves, stems, ink=None, contours=0, crossed=False):
    """Where a glyph is drawn, and its shape when its ink is known (`ink`: the outline's box; `crossed`: drawn
    as an x, `x_shaped`)."""
    st = _nearest_staff(staves, y)
    if st is None:
        return frozenset()
    sp = st.sp
    box = ink or bbox
    h = set()
    if st.top - 0.3 * sp <= y <= st.yb + 0.3 * sp:
        h.add('in staff')
    else:
        h.add('above' if y < st.top else 'below')
    steps = (st.yb - y) / (sp / 2)
    if abs(steps - round(steps)) < 0.15:
        h.add('on grid')
    if x - st.x0 < 4 * sp:
        h.add('staff start')
    w, ht = (box[2] - box[0]) / sp, (box[3] - box[1]) / sp
    if w < 0.7 and (ink is None or ht < 0.7):
        h.add('small')
    if ink is not None:
        if 0.9 <= w <= 1.7 and 0.6 <= ht <= 1.3:
            h.add('head-sized')
        if ht >= 1.8 and w <= 1.4:
            h.add('tall')  # (a flag, a stem-like sign)
        if 0.9 <= w <= 1.7:
            # a note drawn as one glyph: its origin at the head's centre, the ink half a head beyond it on one
            # side and a stem's length on the other (a flag's ink does not reach past its origin like that)
            beyond, other = (box[3] - y) / sp, (y - box[1]) / sp
            if 0.3 <= beyond <= 0.8 and other >= 2.5:
                h.add('stem up')
            elif 0.3 <= other <= 0.8 and beyond >= 2.5:
                h.add('stem down')
        if contours >= 2 and ('head-sized' in h or 'stem up' in h or 'stem down' in h):
            h.add('hollow')  # (an open notehead: an outer contour and a hole)
        if crossed and 0.6 <= w <= 1.7 and 0.6 <= ht <= 1.7:
            h.add('x-shaped')  # (an x notehead: percussion)
        if w >= 1.0 and ht <= 0.7:
            # a flat sign: hanging from a staff line (whole rest) or sitting on one (half rest)
            lines = [st.yb - k * sp for k in range(5)]
            top = any(abs(box[1] - ly) < 0.15 * sp for ly in lines)
            bot = any(abs(box[3] - ly) < 0.15 * sp for ly in lines)
            if top != bot:
                h.add('hangs' if top else 'sits')
    for sx, y0, y1, _ in stems:
        if not (box[0] - 0.15 * sp <= sx <= box[2] + 0.15 * sp and y1 - y0 > 2 * sp):
            continue
        # at the stem's end: the origin (a notehead's), or the tip inside a tall glyph's ink (a flag's origin
        # may be elsewhere)
        if min(abs(y0 - y), abs(y1 - y)) < 0.7 * sp or ('tall' in h and any(
                box[1] - 0.3 * sp <= e <= box[3] + 0.3 * sp for e in (y0, y1))):
            h.add('stem end')
            break
    return frozenset(h)


def survey(pdf, pages=None, backend=None, fnt=None):
    """Read every character of the PDF's fonts (pages: an iterable of page numbers from 1; default all) with the
    profile of `backend` (default: the detected one; none: no profile) or the profile `fnt`."""
    from . import detect, profile_for
    doc = pymupdf.open(pdf)
    pages = tuple(pages or range(1, len(doc) + 1))
    sv = Survey(str(pdf), pages=pages)
    if fnt is None:
        sv.backend = backend or detect(pdf)
        if sv.backend:
            fnt = profile_for(pdf, sv.backend)
            from . import fonts, font_family
            # (a PDF read as another family than its backend's own, MuseScore 2's MScore: that family's file)
            fam = font_family(pdf, sv.backend) or BACKEND_FILE.get(sv.backend) or fonts.identify(doc)
            sv.file = f"src/ungrave/fonts/data/{fam}.toml" if fam else None
    sv.fnt = fnt
    base = fnt or vector.BASE
    sv.fonts = _fonts_of(doc, pages)
    gnames = names.glyph_names(doc, max(pages))
    allheads = []
    crossed = {}  # (font program, glyph) -> whether it is drawn as an x: one answer for all its occurrences
    for pn in pages:
        page = doc[pn - 1]
        r = vector.read_page(page, base)
        staves = vector.find_staves(r.hlines, r.vlines)
        sv.staves += len(staves)
        stems = [v for v in r.vlines if v[2] - v[1] > 1]
        area = page.rect.width * page.rect.height
        for img in page.get_image_info():
            b = pymupdf.Rect(img['bbox'])
            sv.images = max(sv.images, b.width * b.height / area)
        # (a page without staves has no music font: `music_font` may name a text font there)
        musfonts = {f.split('+')[-1] for f in r.music_fonts if f} if staves else set()
        outs = outlines.page_outlines(doc, page)
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    fname = s["font"].split('+')[-1]
                    f = sv.fonts.setdefault(fname, Font(fname, s["font"]))
                    if fname in musfonts:
                        f.usage = 'music'
                    for c in s["chars"]:
                        raw = c["c"]
                        if not raw.strip():
                            continue
                        dec = base.decode(raw, s["font"]) if base.decode else raw
                        ch = f.chars.get(raw)
                        if ch is None:
                            ch = f.chars[raw] = Char(fname, raw, dec)
                            if fnt is not None:
                                ch.role = tables.role_of(fnt, dec)
                            nm = gnames.get(fname, {}).get(ord(raw)) if len(raw) == 1 else None
                            ch.name = nm
                            sm = names.to_smufl(nm) if nm else None
                            if sm is None and len(dec) == 1 and (f.usage == 'music' or not fnt):
                                sm = dec if names.smufl_name(dec) else None
                            ch.smufl = names.smufl_name(sm) if sm else None
                            m = re.match(r'^<(.+)>$', dec)
                            if ch.smufl is None and m:
                                # (a glyph name no table maps: the SMuFL glyph whose name matches best)
                                cands = names.smufl_candidates(m.group(1), 1)
                                if cands:
                                    ch.smufl = (cands[0][0], cands[0][2] + ', by its name')
                        x, y = c["origin"]
                        ol = outlines.find(outs, fname, x, y)
                        ink = ol.bbox if ol is not None else None
                        st = _nearest_staff(staves, y)
                        nc = sum(op[0] == 'm' for op in ol.ops) if ol is not None else 0
                        if ol is not None and ol.glyph not in crossed:
                            crossed[ol.glyph] = x_shaped(ol.ops)
                        hs = _hints(x, y, c["bbox"], staves, stems, ink, nc, ol is not None and crossed[ol.glyph])
                        o = Occ(pn, x, y, tuple(c["bbox"]), s["size"], hs,
                                ink, ol, st.sp if st else None)
                        ch.occ.append(o)
                        if dec in base.NOTEHEADS:
                            allheads.append((pn, o))
    # notehead neighbours: the profile's noteheads, or the most likely ones (on the grid at stem ends)
    if not allheads:
        cand = [c for f in sv.fonts.values() for c in f.chars.values() if c.count >= 5]
        if cand:
            best = max(cand, key=lambda c: c.share('on grid') * c.share('stem end') * min(c.count, 50))
            if best.share('on grid') > 0.6 and best.share('stem end') > 0.4:
                allheads = [(o.page, o) for o in best.occ]
    heads = collections.defaultdict(list)
    for pn, o in allheads:
        heads[pn].append(o)
    for f in sv.fonts.values():
        for ch in f.chars.values():
            for i, o in enumerate(ch.occ):
                sp = o.sp or max(1.0, o.size / 4)
                extra = set()
                for h in heads[o.page]:
                    if abs(h.y - o.y) < 0.75 * sp:
                        if 0 <= h.box[0] - o.box[2] < 1.5 * sp:
                            extra.add('left of head')
                        elif 0 <= o.box[0] - h.box[2] < 1.5 * sp:
                            extra.add('right of head')
                if extra:
                    ch.occ[i] = dataclasses.replace(o, hints=o.hints | extra)
            ch.guess = guess(ch)
    return sv


def guess(ch):
    """(role, value or None, why) for a character, from its SMuFL name, else from where it is drawn; None."""
    if ch.smufl:
        r = smufl_role(ch.smufl[0])
        if r:
            return r[0], r[1], f"SMuFL {ch.smufl[0]}"
        return 'blank', None, f"SMuFL {ch.smufl[0]} ({ch.smufl[1]}): nothing ungrave reads"
    if ch.count < 2:
        return None
    s = ch.share
    inked = ch.ink_size() is not None
    why = ', '.join(t for t in (ch.hint_text(), ch.ink_text()) if t)
    if s('small') >= 0.7 and (s('right of head') >= 0.3 or (inked and s('on grid') >= 0.7 and s('left of head') < 0.3)):
        return 'symbol', 'dot', why
    if s('left of head') >= 0.5 or (s('left of head') >= 0.3 and s('tall') >= 0.5):
        return 'accidental', None, why
    if s('staff start') >= 0.7 and s('in staff') >= 0.7:
        return 'clef', None, why + ' (or key signature / time digit)'
    if s('stem up') + s('stem down') >= 0.7 and s('on grid') >= 0.7:
        return 'note', ('half' if s('hollow') >= 0.5 else 'black', 'up' if s('stem up') >= s('stem down') else 'down'), \
            why + ' (a note drawn as one glyph: head and stem)'
    if s('stem end') >= 0.4 and s('tall') >= 0.5:
        return 'flag', None, why
    if s('stem end') >= 0.4 and s('x-shaped') >= 0.7:
        return 'notehead', 'black x', why + ' (an x notehead: percussion)'
    if s('stem end') >= 0.4 and s('on grid') >= 0.7 and (not inked or s('head-sized') >= 0.5):
        return 'notehead', (None if not inked else 'half' if s('hollow') >= 0.5 else 'black'), why
    if s('stem end') >= 0.4:
        return 'flag', None, why
    if s('in staff') >= 0.8:
        if inked and s('head-sized') >= 0.7:
            return 'notehead', 'whole' if s('hollow') >= 0.5 else None, \
                why + ' (head-sized without a stem: whole or breve; or a rest)'
        if s('hangs') >= 0.7:
            return 'rest', 4, why + ' (hangs from a line: a whole rest)'
        if s('sits') >= 0.7:
            return 'rest', 2, why + ' (sits on a line: a half rest)'
        return 'rest', None, why + ' (or a stemless notehead: whole, breve)'
    if s('above') + s('below') >= 0.7:
        return 'articulation', None, why + ' (or dynamic)'
    return None


# ---------- conventions measured on the glyphs ----------

# font settings measured from the ink of the glyphs of a role: setting -> (role, what it is)
CONVENTIONS = {
    'TIME_SYMBOL_DY': ('time_symbol', "a time symbol's origin below its centre (sp)"),
    'TIME_DIGIT_DY': ('time_digit', "a time digit's origin below its centre (sp)"),
}


def conventions(sv):
    """[(setting, measured value, the profile's value, evidence)] for the font settings the glyphs' ink
    measures (`CONVENTIONS`), where the measure differs from the profile's by a quarter space or more. The
    value is rounded to half spaces."""
    if sv.fnt is None:
        return []
    out = []
    for key, (role, _) in CONVENTIONS.items():
        # (music fonts only: a text font's digits are years and measure numbers)
        dys = sorted((o.y - (o.ink[1] + o.ink[3]) / 2) / o.sp for f in sv.fonts.values() if f.usage == 'music'
                     for c in f.chars.values() if c.role and c.role[0] == role
                     for o in c.occ if o.ink and o.sp and 'in staff' in o.hints)
        if len(dys) < 2:
            continue
        dy = dys[len(dys) // 2]
        if abs(dy - getattr(sv.fnt, key)) >= 0.25:
            out.append((key, round(dy * 2) / 2, getattr(sv.fnt, key),
                        f"{len(dys)} {role} glyphs: origin {dy:.2f} sp below the ink's centre"))
    return out


def set_font_setting(path, key, value):
    """Set `key = value` in the [font] section of the data file `path` (which must have one)."""
    import pathlib
    path = pathlib.Path(path)
    text = path.read_text(encoding='utf-8')
    m = re.search(r'^\[font\][^\n]*\n', text, re.M)
    if m is None:
        raise ValueError(f"{path}: no [font] section")
    line = f"{key} = {json.dumps(value)}  # measured by ungrave-glyphs\n"
    end = re.search(r'^\s*$|^\[', text[m.end():], re.M)
    body_end = m.end() + (end.start() if end else len(text) - m.end())
    body = text[m.end():body_end]
    body, n = re.subn(r'^' + re.escape(key) + r'\s*=.*\n', line, body, flags=re.M)
    _save(path, text[:m.end()] + (body if n else body + line) + text[body_end:])


# ---------- output ----------

def doubts(sv):
    """The characters the tables read one way while their shape and place say another: [(char, (role, value)
    of the tables, the geometric guess)] (same role with another value, or a confident other role). Only the
    characters of fonts no SMuFL name explains (a name outranks the geometry)."""
    out = []
    for f in sv.fonts.values():
        if f.usage != 'music':
            continue
        for c in f.chars.values():
            g = c.guess
            if c.role is None or g is None or c.smufl or g[0] in ('blank', 'clef', 'articulation'):
                continue
            roles = tables.roles_of(sv.fnt, c.decoded)
            if any(r == g[0] and g[1] in (None, v) for r, v in roles):
                continue  # (one of its roles: Capella's '.' is a dot and a staccato)
            if g[0] == c.role[0]:
                # (whole and breve heads look alike)
                if g[1] is not None and g[1] != c.role[1] and {g[1], c.role[1]} != {'whole', 'breve'}:
                    out.append((c, c.role, g))
            elif (g[0] == 'flag' and c.share('tall') >= 0.5) or g[:2] == ('symbol', 'dot'):
                # (another role, where the shape is telling: a flag, a dot)
                out.append((c, c.role, g))
    return sorted(out, key=lambda t: -t[0].count)


def report(sv, all_fonts=False):
    """The survey as text: fonts, then each character (unknown ones of the music fonts, or all)."""
    out = [f"{sv.pdf}: backend {sv.backend or 'none'}; tables: {sv.file or '-'}; "
           f"{sv.staves} staves on {len(sv.pages)} page(s)"]
    for f in sorted(sv.fonts.values(), key=lambda f: (f.usage != 'music', -f.count)):
        nn = sum(1 for c in f.chars.values() if c.name)
        unk = sum(1 for c in f.chars.values() if c.role is None)
        out.append(f"\nfont {f.name} ({f.kind or '?'}{', bitmap glyphs' if f.bitmap else ''}): {f.usage}, "
                   f"{f.count} glyphs, {len(f.chars)} characters, {nn} named"
                   + (f", {unk} unknown" if f.usage == 'music' else '')
                   + f"; in staves {f.share('in staff'):.0%}, on grid {f.share('on grid'):.0%}, "
                     f"at stem ends {f.share('stem end'):.0%}")
        if f.usage != 'music' and not all_fonts:
            continue
        for c in sorted(f.chars.values(), key=lambda c: (c.role is not None, -c.count)):
            if c.role is not None and not all_fonts:
                continue
            what = f"{c.role[0]} {c.role[1]!r}" if c.role else 'UNKNOWN'
            line = f"  {c.label:<18} x{c.count:<5} {what}"
            if c.name:
                line += f"  name {c.name}"
            if c.smufl:
                line += f"  [SMuFL {c.smufl[0]}: {c.smufl[1]}]"
            if c.role is None and c.guess:
                line += f"  -> guess {c.guess[0]}{'' if c.guess[1] is None else ' ' + repr(c.guess[1])}"
            o = c.occ[0]
            line += f"  (p{o.page} {o.x:.0f},{o.y:.0f}; {c.hint_text() or 'no staff nearby'}" \
                + (f"; {c.ink_text()})" if c.ink_text() else ')')
            out.append(line)
    return '\n'.join(out)


def _toml_value(v):
    if v is None:
        return '"?"'
    if isinstance(v, tuple):
        return '[' + ', '.join(_toml_value(x) for x in v) + ']'
    return f'"{v}"' if isinstance(v, str) else str(v)


def snippet(sv, chars=None):
    """The lines to add for the unknown characters (or `chars`), grouped by file and section, as text."""
    chars = sv.unknown() if chars is None else chars
    groups = collections.defaultdict(list)
    for c in chars:
        g = c.guess
        where = f"p{c.occ[0].page} x{c.occ[0].x:.0f}"
        why = f"{c.count}x, {where}" + (f"; {g[2]}" if g else '; ? no guess: see the context sheet')
        file = sv.file or 'src/ungrave/fonts/data/<new family>.toml'
        dec = c.decoded
        m = re.match(r'^<(.+)>$', dec)
        if m and sv.backend == 'lilypond':
            # an Emmentaler name without a SMuFL character
            groups[('src/ungrave/fonts/data/emmentaler.toml', 'names')].append(
                f'"{m.group(1)}" = "U+...?"  # {why}; the SMuFL codepoint (fonts/data/smufl_names.json)')
            continue
        m = re.match(r'^§(.)$', dec)
        if m and sv.backend == 'sibelius':
            b = m.group(1).encode('mac_roman')[0]
            groups[('src/ungrave/fonts/data/opus.toml', 'special')].append(
                f'"0x{b:02X}" = "?"  # {why}; a character of the tables, "" for nothing to read')
            continue
        k = tables.key(dec) if len(dec) == 1 else dec
        if g is None:
            groups[(file, '?')].append(f'"{k}" = "?"  # {why}')
        elif g[0] == 'blank':
            groups[(file, 'blank')].append(f'chars += "{k}"  # {why}')
        else:
            groups[(file, g[0])].append(f'"{k}" = {_toml_value(g[1])}  # {why}')
    out = []
    for (file, sec), lines in sorted(groups.items()):
        head = {'?': 'section unknown', 'blank': "[blank] chars (add to the list)"}.get(sec, f"[{sec}]")
        out.append(f"# {file}, {head}")
        out += lines
        out.append('')
    return '\n'.join(out)


def context_sheet(sv, out, chars=None, per_char=4, margin=3.0):
    """Write a PDF showing each character (default: the unknown ones) in context: crops of the source pages
    (vectors, through `show_pdf_page`) around up to `per_char` occurrences, the glyph drawn over in red from
    its outline (`fonts.outlines`; else its text box framed in red, a box as tall as a line of the font).
    `margin`: crop half-width/height in staff spaces (font size / 4). Each row is numbered (#1, #2...).
    Returns the sheet page of each character."""
    chars = sv.unknown() if chars is None else chars
    where = []
    src = pymupdf.open(sv.pdf)
    doc = pymupdf.open()
    W, H, row, cellw = 842, 595, 92, 190
    page, y = None, H
    for n, c in enumerate(chars, 1):
        if page is None or y + row > H - 20:
            page, y = doc.new_page(width=W, height=H), 20
        where.append(len(doc))
        g = c.guess
        info = f"#{n}  {c.font}  {c.label}  x{c.count}  {('known: ' + c.role[0]) if c.role else 'UNKNOWN'}" \
               + (f"  name {c.name}" if c.name else '') + (f"  [{c.smufl[0]}]" if c.smufl else '') \
               + (f"  guess {g[0]}{'' if g[1] is None else ' ' + str(g[1])}: {g[2]}" if g else '') \
               + (f"  ({c.ink_text()})" if c.ink_text() and not (g and c.ink_text() in g[2]) else '')
        page.insert_text((20, y + 10), info[:160], fontsize=8)
        # occurrences spread over the score
        occ = c.occ[::max(1, len(c.occ) // per_char)][:per_char]
        for i, o in enumerate(occ):
            sp = max(1.0, o.size / 4)
            gx0, gy0, gx1, gy1 = o.bbox
            cx, cy = (gx0 + gx1) / 2, o.y
            clip = pymupdf.Rect(cx - margin * 2 * sp, cy - margin * 1.6 * sp, cx + margin * 2 * sp,
                                cy + margin * 1.6 * sp) & doc_rect(src, o.page)
            scale = min((cellw - 10) / clip.width, (row - 20) / clip.height)
            cell = pymupdf.Rect(20 + i * cellw, y + 14, 20 + i * cellw + clip.width * scale, y + 14 + clip.height * scale)
            page.show_pdf_page(cell, src, o.page - 1, clip=clip)
            def to(p, clip=clip, cell=cell, scale=scale):
                return (cell.x0 + (p[0] - clip.x0) * scale, cell.y0 + (p[1] - clip.y0) * scale)
            if o.outline is not None and o.outline.ops:
                # the glyph itself in red, framed loosely (a dot is easier to find)
                sh = page.new_shape()
                outlines.draw(sh, o.outline.ops, to)
                sh.finish(fill=(0.9, 0, 0), color=None, even_odd=False)
                sh.commit()
                ix0, iy0, ix1, iy1 = o.ink
                pad = 0.25 * sp
                box = pymupdf.Rect(to((ix0 - pad, iy0 - pad)), to((ix1 + pad, iy1 + pad))) & cell
                page.draw_rect(box, color=(1, 0.55, 0.55), width=0.3)
            else:
                box = pymupdf.Rect(to((gx0, gy0)), to((gx1, gy1))) & cell
                page.draw_rect(box, color=(1, 0, 0), width=0.6)
            page.draw_rect(cell, color=(0.7, 0.7, 0.7), width=0.3)
            page.insert_text((cell.x0, cell.y1 + 7), f"p{o.page} {o.x:.0f},{o.y:.0f}", fontsize=5, color=(0.4, 0.4, 0.4))
        y += row
    if not chars:
        doc.new_page(width=W, height=H).insert_text((20, 40), "nothing to show", fontsize=10)
    doc.set_metadata({'creator': 'ungrave glyphs', 'title': f"glyphs of {sv.pdf}"})
    doc.save(out)
    return where


def doc_rect(doc, pno):
    return doc[pno - 1].rect


# ---------- strategy for a font no family reads ----------

@dataclasses.dataclass
class Diagnosis:
    """step: 'rasterized', 'no-staves', 'staff-glyphs', 'no-music-font', 'family' (a known family's tables
    read it), 'names' (its glyph names tell the characters), 'near' (a known layout, some characters unread),
    'new-family' (a stable encoding no family knows), 'reencoded' (codes renumbered per PDF)."""
    step: str
    font: str = None
    family: str = None
    evidence: list = dataclasses.field(default_factory=list)
    proposal: list = dataclasses.field(default_factory=list)
    skeleton: str = None
    survey: Survey = None
    unread: list = dataclasses.field(default_factory=list)  # the music font's characters left to define

    def text(self):
        out = [f"diagnosis: {self.step}" + (f" (font {self.font})" if self.font else '')
               + (f", family {self.family}" if self.family else '')]
        out += [f"  - {e}" for e in self.evidence]
        if self.proposal:
            out.append("proposal:")
            out += [f"  {i}. {p}" for i, p in enumerate(self.proposal, 1)]
        if self.skeleton:
            out += ['', self.skeleton]
        return '\n'.join(out)


def _families():
    """(family, profile, decode, font filter) of every family read by content (`fonts.families`; those
    recognised by font name alone, as Emmentaler, are handled before)."""
    from . import fonts
    return [(f.name, f.font, f.font.decode, (lambda n, f=f: n in f.names) if f.names else None)
            for f in fonts.families() if not f.by_name]


def _backend(family):
    """The backend a family's PDFs go to (`FAMILY_BACKENDS`, else the generic one)."""
    from . import FAMILY_BACKENDS
    return FAMILY_BACKENDS.get(family, 'generic')


def family_fit(font, fam, fnt, dec):
    """How well a family's tables read a font: (share of glyphs read, share of characters read, share of
    staff-start glyphs that are its clefs, noteheads read)."""
    read = total = heads = 0
    distinct = 0
    start = clefs = 0
    known = tables.known(fnt, tables.STAFF_ROLES) - {' ', ''}
    for c in font.chars.values():
        d = dec(c.raw, font.full) if dec else c.raw
        total += c.count
        if d in known:
            read += c.count
            distinct += 1
        if d in fnt.NOTEHEADS:
            heads += c.count
        n0 = sum('staff start' in o.hints and 'in staff' in o.hints for o in c.occ)
        start += n0
        if d in fnt.CLEFS:
            clefs += n0
    return read / max(1, total), distinct / max(1, len(font.chars)), clefs / max(1, start), heads


def diagnose(pdf, pages=None):
    """A strategy for reading the PDF's music font, from its fonts and geometry alone (no metadata)."""
    from . import encore, fonts
    doc = pymupdf.open(pdf)
    pages = tuple(pages or range(1, min(len(doc), 4) + 1))
    sv = survey(pdf, pages, fnt=vector.BASE)
    sv.backend = None
    dg = Diagnosis('?', survey=sv)
    bitmap = [f.name for f in sv.fonts.values() if f.bitmap]
    if not sv.staves:
        if encore.detect(doc):
            dg.step = 'staff-glyphs'
            dg.evidence.append("no staff lines drawn as lines; a font draws them as '=' glyphs (Encore)")
            dg.proposal.append("read with the Encore backend: `ungrave-cli -s encore`")
        elif bitmap or sv.images > 0.3:
            dg.step = 'rasterized'
            if bitmap:
                dg.evidence.append(f"Type3 fonts drawing their glyphs as bitmap images: {', '.join(bitmap)}")
            if sv.images > 0.3:
                dg.evidence.append(f"an image covers {sv.images:.0%} of a page")
            dg.proposal.append("the music is rasterized: outside what ungrave reads (it reads vector PDFs only)")
        else:
            dg.step = 'no-staves'
            dg.evidence.append("no staff lines (5 equally spaced horizontal lines) on the pages read")
            dg.proposal.append("not a score ungrave can read, or its staves are drawn in a way not handled "
                               "(check `layout.find_staves` on a page)")
        return dg
    dg.evidence.append(f"{sv.staves} staves on pages {pages[0]}-{pages[-1]}")
    # the music font: glyphs on the staves, on the grid, at stem ends
    cands = sorted((f for f in sv.fonts.values() if f.count >= 10 and f.share('in staff') >= 0.4),
                   key=lambda f: -(f.share('in staff') + f.share('on grid') + f.share('stem end')) * f.count)
    for f in cands[:3]:
        dg.evidence.append(f"font {f.name}: {f.count} glyphs, in staves {f.share('in staff'):.0%}, on grid "
                           f"{f.share('on grid'):.0%}, at stem ends {f.share('stem end'):.0%}")
    if bitmap:
        dg.evidence.append(f"bitmap Type3 fonts (rasterized glyphs): {', '.join(bitmap)}")
    if not cands:
        dg.step = 'no-music-font'
        dg.proposal.append("no font's glyphs sit on the staves: the symbols may be drawn as paths (not readable "
                           "as glyphs) or as bitmaps")
        return dg
    f = cands[0]
    dg.font = f.name
    # a known family's tables
    for fam in fonts.families():
        if fam.by_name and f.name in fam.names:
            dg.step, dg.family = 'family', fam.name
            dg.evidence.append(f"a {fam.name} font: read through its glyph names")
            dg.proposal.append(f"convert with `-s {_backend(fam.name)}`")
            return dg
    fits = []
    for fam, fnt, dec, only in _families():
        if only and not only(f.name):
            continue
        fits.append((fam, fnt) + family_fit(f, fam, fnt, dec))
    for fam, fnt, occ, dist, clef, heads in sorted(fits, key=lambda t: -t[2]):
        dg.evidence.append(f"{fam} tables read {occ:.0%} of its glyphs ({dist:.0%} of its characters), "
                           f"{clef:.0%} of its staff-start glyphs as clefs, {heads} noteheads")
    best = max(fits, key=lambda t: (t[2] >= 0.8 and t[5] > 0, t[2]))
    if best[2] >= 0.8 and best[5]:
        dg.step, dg.family = 'family', best[0]
        b = _backend(best[0])
        dg.proposal.append(f"the {best[0]} tables read it: convert with `-s {b}` (the program's habits are then "
                           + (f"{b}'s" if b != 'generic' else f"those its [font] names") + "); if `fonts.identify` "
                           "misses it, see its share threshold")
        return dg
    # glyph names
    named = [c for c in f.chars.values() if c.name]
    smufl_named = [c for c in named if c.smufl]
    if named:
        dg.evidence.append(f"{len(named)}/{len(f.chars)} characters named in the font, {len(smufl_named)} "
                           f"understood as SMuFL glyphs")
    else:
        dg.evidence.append("no glyph names in the font (only numbering names, if any)")
    if len(smufl_named) >= 0.5 * len(f.chars) and any(c.guess and c.guess[0] == 'notehead' for c in smufl_named):
        dg.step = 'names'
        dg.unread = sorted((c for c in f.chars.values() if not c.smufl), key=lambda c: -c.count)
        dg.proposal += [
            f"read {f.name} by its glyph names onto the SMuFL tables: `ungrave-glyphs {pdf} --wizard` writes a "
            f"data file `src/ungrave/fonts/data/{slug(f.name)}.toml` with `extends = \"smufl\"` and a [font] section "
            f"(names = [\"{f.name}\"], encoding = \"glyph-names\"): no Python needed",
            "names that don't resolve: a [names] section in that file (name -> SMuFL codepoint), as "
            "emmentaler.toml"]
        return dg
    # a known layout with gaps
    near = max(fits, key=lambda t: (t[4] >= 0.5 and t[3] >= 0.3, t[3]))
    if near[4] >= 0.5 and near[3] >= 0.3:
        dg.step, dg.family = 'near', near[0]
        fnt = near[1]
        dec = dict((fam, d) for fam, _, d, _ in _families())[near[0]]
        unread = [c for c in f.chars.values() if (dec(c.raw, f.full) if dec else c.raw)
                  not in tables.known(fnt)]
        dg.evidence.append(f"its staff-start glyphs are {near[0]} clefs; unread: "
                           + ' '.join(c.label for c in sorted(unread, key=lambda c: -c.count)))
        dg.proposal += [
            f"probably a variant of the {near[0]} font: `ungrave-glyphs {pdf} --wizard` makes it a family of its "
            f"own, `src/ungrave/fonts/data/{slug(f.name)}.toml` (`extends = \"{near[0]}\"`, [font] names = "
            f"[\"{f.name}\"]), and asks for the unread characters (check them on the sheet)",
            "`--write` instead: the same file with the unread characters as [todo] entries, to complete by hand",
            "no Python needed: a family named in its [font] is recognised by its font name"]
        dg.unread = sorted(unread, key=lambda c: -c.count)
        dg.skeleton = _skeleton(dg.unread, f"# unread characters of {f.name} "
                                f"(geometry guesses: check them on the sheet)")
        return dg
    codes = sorted(ord(c) for c in f.chars if len(c) == 1)
    dense = codes and codes[0] <= 2 and codes[-1] < 64 and len(codes) >= 0.6 * (codes[-1] - codes[0] + 1)
    dg.unread = sorted((c for c in f.chars.values() if c.raw.strip()), key=lambda c: -c.count)
    skel = _skeleton(dg.unread,
                     f"# skeleton for {f.name}: geometry guesses, '?' to fill in (check on the context sheet)")
    dg.skeleton = skel
    if dense:
        dg.step = 'reencoded'
        dg.evidence.append(f"codes {codes[0]}..{codes[-1]}: numbered in order of use by the PDF printer, not the "
                           "font's own encoding")
        dg.proposal += [
            "the codes are this PDF's own: a table for them reads this PDF only. Its glyphs are recognised by their "
            "shapes when a PDF of the same font family has been read before (`fonts.shapes`: the signatures ungrave "
            "ships, and those it learns from each conversion in your data folder); none matched. Converting a PDF of "
            "this family whose codes are readable teaches them, then convert this one again",
            "check the guesses on the context sheet (`--sheet`, or `--wizard`)"]
    else:
        dg.step = 'new-family'
        dg.evidence.append("readable codes, no glyph names, no known family's layout: a font ungrave doesn't know")
        dg.proposal += [
            f"`ungrave-glyphs {pdf} --wizard` makes it a family: `src/ungrave/fonts/data/{slug(f.name)}.toml` with "
            "a [font] section (its font name, encoding, whose drawing habits) and each character's meaning, asked "
            "in turn (`--write`: the skeleton below as [todo] entries, to complete by hand)",
            "no Python needed: `ungrave` then recognises the font by its name; Python only for an encoding the "
            "[font] encodings don't cover (fonts/generic.py)",
            "then `ungrave-glyphs` on the PDF again: what is still UNKNOWN"]
    return dg


def slug(font):
    """A family name for a font name: 'NWC2STDA' -> 'nwc2stda'."""
    return re.sub(r'[^a-z0-9]+', '_', font.split('+')[-1].lower()).strip('_') or 'font'


def _skeleton(chars, head):
    sec = collections.defaultdict(list)
    first_head = True
    for c in chars:
        if not c.raw.strip():
            continue
        g = c.guess
        k = tables.key(c.raw)
        if g is None:
            sec['?'].append(f'"{k}" = "?"  # {c.count}x, {c.hint_text() or "no staff nearby"}')
            continue
        v = g[1]
        if g[0] == 'notehead' and v is None and first_head:
            v, first_head = 'black', False  # the most frequent notehead
        sec[g[0]].append(f'"{k}" = {_toml_value(v)}  # ? {c.count}x, {g[2]}')
    out = [head]
    order = list(tables.ROLES) + ['symbol', 'blank', '?']
    for s in sorted(sec, key=order.index):
        out.append(f"\n[{s}]" if s != '?' else "\n# role unknown")
        out += sec[s]
    return '\n'.join(out)


# ---------- writing [todo] entries ----------

def _toml():
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    return tomllib


def _todo_value(v):
    if v is None:
        return '"?"'
    if isinstance(v, tuple):
        return '[' + ', '.join(_todo_value(x) for x in v) + ']'
    return json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v)


def _why(c):
    g = c.guess
    o = c.occ[0]
    return f"{c.count}x, p{o.page} x{o.x:.0f} y{o.y:.0f}, font {c.font}" + (f"; name {c.name}" if c.name else '') \
        + (f"; {g[2]}" if g else f"; {c.hint_text() or 'no staff nearby'}")


def writable(c):
    """Whether a [todo] entry can hold the character (not an Emmentaler name or an OpusSpecial byte)."""
    return len(c.decoded) == 1 and not re.match(r'^<.+>$|^§.$', c.decoded)


def unwritable_why(c):
    """Why the wizard can't record the character (`writable` is false), for the user."""
    if re.match(r'^§.$', c.decoded):
        return ("a character of Sibelius's OpusSpecial font: its byte is mapped onto a character of the Opus "
                "tables in opus.toml's [special] section, which the wizard doesn't write")
    if re.match(r'^<.+>$', c.decoded):
        return "a glyph name no table maps: it goes in the [names] section of the font's tables"
    return "a character the tables can't hold as one key"


def entry(key, role, value, ok, why):
    """One [todo] line."""
    if role == 'blank':
        value = ''
    return (f'"{key}" = {{ role = "{role}", value = {_todo_value(value)}, ok = {"true" if ok else "false"}, '
            f'why = {json.dumps(why, ensure_ascii=False)} }}')


def todo_line(c):
    """The [todo] entry for a character (see `tables.TODO_DOC`): its key, the guess as role and value, ok = false
    and the evidence. None for a character a [todo] entry can't hold."""
    if not writable(c):
        return None
    role, value = ('?', None) if c.guess is None else c.guess[:2]
    return entry(tables.key(c.decoded), role, value, False, _why(c))


def _with_todo(text, path, header=None, extends=None):
    """The file's text with a [todo] section at its end (made with its legend if missing)."""
    if not text:
        text = (f"# {header}\n" if header else '') + (f'\nextends = "{extends}"\n' if extends else '')
    m = list(re.finditer(r'^\[([^\]]+)\]', text, re.M))
    if m and m[-1].group(1) == 'todo':
        return text.rstrip('\n') + '\n'
    if any(x.group(1) == 'todo' for x in m):
        raise ValueError(f"{path}: [todo] must be the last section to add to it")
    legend = ''.join(f"#   {r:<15} {d}\n" for r, (_, _, d) in tables.ROLES.items()) \
        + f"#   {'symbol':<15} value: {', '.join(tables.SYMBOLS)}\n#   {'blank':<15} known, nothing to read (spaces, decorations)\n"
    return text.rstrip() + "\n\n# To complete: check each guess (`ungrave-glyphs <pdf> --sheet s.pdf` shows them, " \
        "`--wizard` asks),\n# set role and value, then ok = true; entries with ok = false are not read. " \
        "Roles and their values:\n" + legend + "[todo]\n"


def _save(path, text):
    _toml().loads(text)  # (never write a file that doesn't parse)
    path.parent.mkdir(parents=True, exist_ok=True)  # (the user's data folder, at the first answer)
    path.write_text(text, encoding='utf-8')
    tables.clear()


def write_todo(chars, path, extends=None, header=None):
    """Append [todo] entries for `chars` to the data file `path` (created if missing, with `extends` and a
    `header` comment), skipping characters the file already has. [todo] stays the file's last section.
    Returns (number written, characters skipped as not writable)."""
    import pathlib
    path = pathlib.Path(path)
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    have = set()
    for v in (_toml().loads(text) if text else {}).values():
        if isinstance(v, dict):
            have |= {tables.char(k) for k in v}
    lines, skipped = [], []
    for c in chars:
        if c.decoded in have:
            continue
        line = todo_line(c)
        if line is None:
            skipped.append(c)
            continue
        have.add(c.decoded)
        lines.append(line)
    if lines:
        _save(path, _with_todo(text, path, header, extends) + '\n'.join(lines) + '\n')
    return len(lines), skipped


def set_todo(path, c, role, value, ok, extends=None, header=None):
    """Write the [todo] entry of character `c` in the data file `path` (replacing its entry there if any)."""
    import pathlib
    path = pathlib.Path(path)
    text = _with_todo(path.read_text(encoding='utf-8') if path.exists() else '', path, header, extends)
    key = tables.key(c.decoded)
    line = entry(key, role, value, ok, _why(c))
    start = text.index('\n[todo]\n') if '\n[todo]\n' in text else text.index('[todo]\n')
    pat = re.compile(r'^' + re.escape(json.dumps(key, ensure_ascii=False)) + r' = \{.*$', re.M)
    head, todo = text[:start], text[start:]
    todo, n = pat.subn(lambda m: line, todo)
    _save(path, head + (todo if n else todo + line + '\n'))


def _section_span(text, sec):
    """(start of the body, end) of section [sec] in the file's text (its end: the next section or the [todo]
    legend), or None."""
    m = re.search(r'^\[' + re.escape(sec) + r'\][^\n]*\n', text, re.M)
    if not m:
        return None
    nxt = re.search(r'^(?:\[|# To complete)', text[m.end():], re.M)
    return m.end(), m.end() + (nxt.start() if nxt else len(text) - m.end())


def _put_line(text, sec, pat, line, comment=None):
    """The text with `line` in section [sec]: replacing the line matching `pat` there, else at the section's end;
    a missing section is made before the [todo] legend (or [todo]), else at the file's end."""
    span = _section_span(text, sec)
    if span:
        a, b = span
        body, n = pat.subn(lambda m: line + ('\n' if m.group(0).endswith('\n') else ''), text[a:b], count=1)
        if not n:
            stripped = body.rstrip('\n')
            body = stripped + ('\n' if stripped else '') + line + ('\n\n' if b < len(text) else '\n')
        return text[:a] + body + text[b:]
    block = f"[{sec}]{'  # ' + comment if comment else ''}\n" + line + '\n'
    # (before the first section that comes after it in the usual order, else before the [todo] legend)
    order = list(tables.ROLES) + ['symbol', 'blank']
    later = order[order.index(sec) + 1:] if sec in order else []
    t = re.search(r'^\[(?:' + '|'.join(map(re.escape, later)) + r')\]', text, re.M) if later else None
    t = t or re.search(r'^(?:# To complete|\[todo\])', text, re.M)
    if t:
        return text[:t.start()] + block + '\n' + text[t.start():]
    return text.rstrip('\n') + '\n\n' + block if text.strip() else block


def _key_pat(k):
    return re.compile(r'^' + re.escape(json.dumps(k, ensure_ascii=False)) + r' = .*\n?', re.M)


def _drop_todo(text, k):
    """The text without the [todo] entry of key `k`; without [todo] and its legend once it is empty."""
    span = _section_span(text, 'todo')
    if not span:
        return text
    a, b = span
    body = _key_pat(k).sub('', text[a:b])
    text = text[:a] + body + text[b:]
    if not body.strip():
        m = re.search(r'^(?:# To complete[^\n]*\n(?:#[^\n]*\n)*)?\[todo\][^\n]*\n', text, re.M)
        text = text[:m.start()].rstrip('\n') + '\n' + text[m.end():].strip('\n')
        text = text.rstrip('\n') + '\n'
    return text


def _drop_entry(text, c, role, value):
    """The text without the answer (role, value) of character `c` in its section (see `set_entry`)."""
    k = tables.key(c)
    if role in tables.ROLES or role == 'symbol':
        span = _section_span(text, role)
        if span:
            text = text[:span[0]] + _key_pat(k).sub('', text[span[0]:span[1]], count=1) + text[span[1]:]
        return text
    if role == 'blank':
        keys = [x for x in _toml().loads(text).get('blank', {}).get('chars', []) if x != k]
        return _put_line(text, 'blank', re.compile(r'^chars = .*\n?', re.M), "chars = " + json.dumps(keys, ensure_ascii=False))
    return text


def set_entry(path, c, role, value, extends=None, header=None, replaces=None):
    """Write the confirmed meaning of character `c` into its section of the data file `path` (made if missing):
    [role] or [symbol] "key" = value, or [blank] chars; its [todo] entry, if any, is removed (and [todo]
    with its legend once empty). `replaces`: an earlier (role, value) of `c` to take out (an answer changed)."""
    import pathlib
    path = pathlib.Path(path)
    text = path.read_text(encoding='utf-8') if path.exists() else _preamble(header, extends)
    k = tables.key(c.decoded if hasattr(c, 'decoded') else c)
    ch = tables.char(k)
    if replaces:
        text = _drop_entry(text, ch, *replaces)
    d = _toml().loads(text) if text.strip() else {}
    if role in tables.ROLES:
        text = _put_line(text, role, _key_pat(k), f"{json.dumps(k, ensure_ascii=False)} = {_todo_value(value)}",
                         tables.ROLES[role][2])
    elif role == 'symbol':
        if value in tables.ONE_CHAR:  # (one glyph each: it replaces the file's earlier one)
            for other, v in d.get('symbol', {}).items():
                if v == value and other != k:
                    text = _drop_entry(text, tables.char(other), 'symbol', v)
        text = _put_line(text, 'symbol', _key_pat(k), f"{json.dumps(k, ensure_ascii=False)} = {json.dumps(value)}",
                         tables.SYMBOL_DOC)
    elif role == 'blank':
        keys = [x for x in d.get('blank', {}).get('chars', []) if x != k] + [k]
        text = _put_line(text, 'blank', re.compile(r'^chars = .*\n?', re.M),
                         "chars = " + json.dumps(keys, ensure_ascii=False))
    else:
        raise ValueError(f"role {role!r}")
    _save(path, _drop_todo(text, k))


def _unset(path, c, answer):
    """Take character `c`'s answer (role, value) out of its section of the data file `path`."""
    import pathlib
    path = pathlib.Path(path)
    _save(path, _drop_entry(path.read_text(encoding='utf-8'), c, *answer))


def settle(path):
    """Move the completed (ok = true) [todo] entries of the data file `path` to their sections. Returns how many."""
    import pathlib
    path = pathlib.Path(path)
    if not path.exists():
        return 0
    todo = _toml().loads(path.read_text(encoding='utf-8')).get('todo', {})
    n = 0
    for k, e in todo.items():
        if e.get('ok'):
            v = e.get('value')
            set_entry(path, k, e.get('role'), tuple(v) if isinstance(v, list) else v)
            n += 1
    return n


def _preamble(header=None, extends=None):
    return (f"# {header}\n" if header else '') + (f'\nextends = "{extends}"\n' if extends else '')


def set_font(path, settings, extends=None, header=None, comment=None, blank=()):
    """Give the data file `path` a [font] section (`settings`: its keys, see `tables.FONT_KEYS`), placed before
    its other sections, unless it has one; `blank`: characters for a [blank] section after it (the font's
    spaces; with `extends`, the parent's blank characters are kept). Returns whether it was written."""
    import pathlib
    path = pathlib.Path(path)
    text = path.read_text(encoding='utf-8') if path.exists() else _preamble(header, extends)
    if 'font' in (_toml().loads(text) if text else {}):
        return False
    block = f"[font]{'  # ' + comment if comment else ''}\n" + ''.join(
        f"{k} = {json.dumps(list(v) if isinstance(v, tuple) else v, ensure_ascii=False)}\n"
        for k, v in settings.items()) + '\n'
    d = _toml().loads(text) if text else {}
    if blank and 'blank' not in d:
        keep = set(tables.raw(extends).get('blank', {}).get('chars', [])) if extends else set()
        keys = sorted(keep | {tables.key(c) for c in blank})
        block += "[blank]  # known glyphs with nothing to read (here: the font's spaces)\nchars = " + json.dumps(keys) + '\n\n'
    # (before the first section, or the [todo] legend; an older header naming the source PDF loses that)
    text = re.sub(r'^(# glyph tables for .*?) \(from [^)]*\)', r'\1', text, count=1)
    m = re.search(r'^(?:\[|# To complete)', text, re.M)
    text = (text[:m.start()] + block + text[m.start():]) if m else text.rstrip('\n') + '\n\n' + block
    _save(path, text)
    return True


PROGRAMS = ('generic', 'musescore', 'finale', 'sibelius', 'capella', 'lilypond')


def font_guess(dg, doc=None):
    """The [font] settings the diagnosis points to, and `extends`: names = the music font's name; encoding from
    its codes (U+F0xx: a symbol font) or glyph names; program from the PDF's creator/producer if it names one,
    else the near family's, else generic."""
    raw = [c.raw for c in dg.unread]
    settings = {'names': [dg.font]}
    extends = {'near': dg.family, 'names': 'smufl'}.get(dg.step)
    if dg.step == 'names':
        settings['encoding'] = 'glyph-names'
    elif dg.step != 'near':
        settings['encoding'] = 'symbol' if any(len(r) == 1 and 0xF000 <= ord(r) <= 0xF0FF for r in raw) else 'unicode'
    meta = ' '.join((doc.metadata or {}).get(k) or '' for k in ('creator', 'producer')).lower() if doc else ''
    prog = next((p for p in PROGRAMS[1:] if p in meta), None)
    if prog is None and extends:
        from .fonts import generic
        prog = generic.program(extends) if tables.exists(extends) else None
    settings['program'] = prog or 'generic'
    return settings, extends


def _spaces(doc, font, pages):
    """The whitespace characters font `font` (name without subset prefix) sets on these pages."""
    out = set()
    for pn in pages:
        for b in doc[pn - 1].get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if s["font"].split('+')[-1] == font:
                        out |= {c["c"] for c in s["chars"] if c["c"] and not c["c"].strip()}
    return sorted(out)


def defined(path):
    """The characters the data file `path` already gives a meaning (its sections, completed [todo] entries)."""
    import pathlib
    path = pathlib.Path(path)
    d = _toml().loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    out = set()
    for sec, v in d.items():
        if sec in tables.ROLES or sec == 'symbol':
            out |= {tables.char(k) for k in v}
        elif sec == 'todo':
            out |= {tables.char(k) for k, e in v.items() if e.get('ok')}
        elif sec == 'blank':
            out |= set(tables.chars(v.get('chars', [])))
    return out


def set_name(path, name, c):
    """Record glyph name -> character in the [names] section of the data file `path` (created if missing, before
    [todo]); replaces an earlier line for that name."""
    import pathlib
    path = pathlib.Path(path)
    text = path.read_text(encoding='utf-8') if path.exists() else ''
    sm = names.smufl_name(c)
    line = f'{json.dumps(name)} = "{tables.key(c)}"' + (f"  # {sm[0]}" if sm else '') + '\n'
    pat = re.compile(r'^' + re.escape(json.dumps(name)) + r' = .*\n', re.M)
    if pat.search(text):
        text = pat.sub(lambda m: line, text)
    else:
        m = re.search(r'^\[names\][^\n]*\n', text, re.M)
        if m:
            nxt = re.search(r'^\[', text[m.end():], re.M)
            at = m.end() + (nxt.start() if nxt else len(text) - m.end())
            body = text[m.end():at].rstrip('\n')
            text = text[:m.end()] + body + ('\n' if body else '') + line + ('\n' if nxt else '') + text[at:]
        else:
            t = re.search(r'^(?:# To complete|\[todo\])', text, re.M)
            block = "[names]  # glyph name -> character of the tables\n" + line + '\n'
            text = text[:t.start()] + block + text[t.start():] if t else text.rstrip('\n') + '\n\n' + block
    _save(path, text)


def _ask_name(c, ask, say):
    """For a character known by an unmapped glyph name ('<scripts.mordent>'): the SMuFL glyph it is, chosen
    from the glyphs whose names match (Enter: the first). Returns the character, '' (skip), None (back),
    or 'q'."""
    name = c.decoded[1:-1]
    cands = names.smufl_candidates(name)
    if not cands:
        say(f"  no SMuFL glyph's name matches {name!r}: look it up in fonts/data/smufl_names.json")
        return ''
    say(f"  the glyph name {name!r} is not mapped; SMuFL glyphs with matching names:")
    for i, (sn, _, d) in enumerate(cands, 1):
        say(f"    {i} {sn} ({d})")
    while True:
        a = ask("  which one [Enter: 1], 0 none of them, b back, q quit: ").strip()
        if a in ('b', 'q'):
            return None if a == 'b' else 'q'
        if a == '0':
            return ''
        if not a or (a.isdigit() and 1 <= int(a) <= len(cands)):
            return cands[int(a or 1) - 1][1]


def ask_font(settings, ask, say):
    """Confirm the guessed [font] settings (Enter keeps each guess). Returns them, or None (quit)."""
    out = dict(settings)
    say(f"\nthe font: {', '.join(out['names'])}; it will be recognised by this name")
    if 'encoding' in out:
        encs = ('unicode', 'symbol', 'glyph-names')
        say("  how the PDF gives its characters: 1 unicode (as they are)  2 symbol (U+F000 + byte, Mac Roman: "
            "Maestro-like)  3 glyph-names (by the names the font stores)")
        while True:
            a = ask(f"  encoding [Enter: {out['encoding']}], q quit: ").strip()
            if a == 'q':
                return None
            if not a or (a.isdigit() and 1 <= int(a) <= 3):
                out['encoding'] = encs[int(a) - 1] if a else out['encoding']
                break
    say("  which program made the score? its drawing habits (stems, lyrics, voices...) are read as that "
        "program's; unsure: generic")
    say('  ' + '  '.join(f"{i} {p}" for i, p in enumerate(PROGRAMS, 1)))
    while True:
        a = ask(f"  program [Enter: {out['program']}], q quit: ").strip()
        if a == 'q':
            return None
        if not a or (a.isdigit() and 1 <= int(a) <= len(PROGRAMS)):
            out['program'] = PROGRAMS[int(a) - 1] if a else out['program']
            return out


# ---------- wizard ----------

ROLE_KEYS = [('n', 'notehead'), ('N', 'note'), ('r', 'rest'), ('a', 'accidental'), ('c', 'clef'), ('f', 'flag'),
             ('o', 'tremolo'), ('t', 'time_digit'), ('T', 'time_symbol'), ('u', 'tuplet_digit'), ('x', 'articulation'),
             ('d', 'dynamic'), ('m', 'metronome_note'), ('s', 'symbol'), ('k', 'blank')]
CHOICES = {
    'notehead': [('black', 'black (filled)'), ('half', 'half (open)'), ('whole', 'whole'), ('breve', 'breve'), ('longa', 'longa'),
                 ('black x', 'x, black (percussion)'), ('half x', 'x, half (open x)'),
                 ('black diamond', 'diamond, black'), ('half diamond', 'diamond, open (harmonic)'),
                 ('black triangle', 'triangle, black'), ('black inverted triangle', 'triangle down, black'),
                 ('black square', 'square, black'), ('black slash', 'slash (rhythm)'),
                 ('black circle-x', 'circled x'), ('black cross', 'cross (+)')],
    'note': [((h, w), f'{h}, stem {w}') for h in ('black', 'half') for w in ('up', 'down')],
    'rest': [(16, 'longa'), (8, 'breve'), (4, 'whole'), (2, 'half'), (1, 'quarter'), ('1/2', 'eighth'), ('1/4', '16th'),
             ('1/8', '32nd'), ('1/16', '64th')],
    'accidental': [(-1, 'flat'), (0, 'natural'), (1, 'sharp'), (2, 'double sharp'), (-2, 'double flat')],
    'clef': [('treble', 'treble (G)'), ('treble8', 'treble, octave below'), ('treble8va', 'treble, octave above'),
             ('treble15ma', 'treble, two octaves above'),
             ('bass', 'bass (F)'), ('bass8', 'bass, octave below'), ('c', 'C clef (its line gives alto, tenor...)'),
             ('percussion', 'percussion (||)')],
    'time_symbol': [((4, 4, 'common'), 'common time (C)'), ((2, 2, 'cut'), 'cut time')],
    'flag': [(1, 'eighth'), (2, '16th'), (3, '32nd'), (4, '64th')],
    'tremolo': [(1, 'one stroke'), (2, 'two strokes'), (3, 'three strokes'), (4, 'four strokes')],
    'articulation': [('accent', 'accent >'), ('staccato', 'staccato'), ('tenuto', 'tenuto'),
                     ('staccatissimo', 'staccatissimo'), ('marcato', 'marcato ^'), ('fermata', 'fermata (above)'),
                     ('fermata-below', 'fermata below (inverted)'), ('breath', 'breath mark'), ('caesura', 'caesura'),
                     ('caesura-single', 'caesura (one stroke)'), ('trill', 'trill (tr)'),
                     ('mordent', 'mordent (with a stroke)'), ('inverted-mordent', 'inverted mordent (short trill)'),
                     ('turn', 'turn'), ('inverted-turn', 'inverted turn'), ('up-bow', 'up bow (strings)'),
                     ('down-bow', 'down bow (strings)'), ('harmonic', 'harmonic (small circle)'),
                     ('arpeggio', 'arpeggio (wiggle left of a chord)'),
                     ('accent staccato', 'accent and staccato (one glyph)'),
                     ('tenuto staccato', 'tenuto and staccato (louré, one glyph)'),
                     ('marcato staccato', 'marcato and staccato (one glyph)')],
    'metronome_note': [(v, v) for v in ('breve', 'whole', 'half', 'quarter', 'eighth', '16th')],
    'symbol': [(k, d) for k, (_, d) in tables.SYMBOLS.items()],
}


def _typed_value(role, text):
    """A value typed for a role ('16', '3/2', 'treble', '3 2 cut' for a time symbol), as the tables write it
    and checked with their parser; None if it isn't one."""
    parse = tables.ROLES[role][1]
    words = text.replace(',', ' ').split()
    if not words:
        return None
    if role == 'note':
        if len(words) == 2 and words[0] in ('black', 'half', 'whole', 'breve') and words[1] in ('up', 'down'):
            return tuple(words)
        return None
    if role == 'notehead':
        # (the kind, then any shape MusicXML names: '=whole slash', '=half arrow up')
        try:
            kind, shape = tables.head_value(' '.join(words))
        except ValueError:
            return None
        return f"{kind} {shape}" if shape else kind
    if role == 'time_symbol':
        if len(words) < 2 or not words[0].isdigit() or not words[1].isdigit():
            return None
        return (int(words[0]), int(words[1])) + tuple(words[2:3])
    v = words[0]
    v = int(v) if re.fullmatch(r'-?\d+', v) else v
    try:
        parse(v)
    except (ValueError, ZeroDivisionError, TypeError):
        return None
    if role == 'articulation' and len(words) > 1:
        # (several drawn as one glyph: each one the reader knows)
        known_ = [x for x, _ in CHOICES['articulation'] if ' ' not in x]
        return ' '.join(words) if all(w in known_ for w in words) else None
    if parse is str and role in ('notehead', 'clef', 'articulation', 'metronome_note') \
            and v not in [x for x, _ in CHOICES.get(role, ())]:
        return None  # (names the reader knows: the menu's)
    return v


def _ask_value(role, default, ask, say):
    """The value of a role, asked with a menu (or typed: digits, dynamic letters). None: go back."""
    if role == 'blank':
        return ''
    if role in ('time_digit', 'tuplet_digit'):
        while True:
            a = ask(f"  digit 0-9{f' [Enter: {default}]' if default is not None else ''}, b back: ").strip()
            if a == 'b':
                return None
            if not a and default is not None:
                return default
            if a.isdigit() and len(a) == 1:
                return int(a)
    if role == 'dynamic':
        while True:
            a = ask(f"  letters it spells (p, f, mf, sfz...){f' [Enter: {default}]' if default else ''}, "
                    "b back: ").strip()
            if a == 'b':
                return None
            if not a and default:
                return default
            if re.fullmatch(r'[pmfszrn]+', a):
                return a
    opts = CHOICES[role]
    vals = [v for v, _ in opts]
    d = vals.index(default) + 1 if default in vals else None
    say('  ' + '  '.join(f"{i} {label}" for i, (_, label) in enumerate(opts, 1)))
    other = role in tables.ROLES  # (a value of the tables' own kind can be typed: '=16', '=3/2')
    while True:
        a = ask(f"  value 1-{len(opts)}{f' [Enter: {d}]' if d else ''}{', =other value' if other else ''}, "
                "b back: ").strip()
        if a == 'b':
            return None
        if not a and d:
            return vals[d - 1]
        if a.isdigit() and 1 <= int(a) <= len(opts):
            return vals[int(a) - 1]
        if other and a.startswith('='):
            v = _typed_value(role, a[1:].strip())
            if v is not None:
                return v
            say(f"  (not a value of {role}: {tables.ROLES[role][2]})")


def wizard(chars, path, ask=input, say=print, sheet_pages=None, extends=None, header=None, names_path=None, fnt=None,
           backend=None):
    """Go through the characters one by one: show what is known of each, ask its role and value (Enter takes
    the guess), and write the answer into its section of the data file `path` (`set_entry`; `l`: a pre-filled
    [todo] entry, for later; `b`: back to the previous one; `q`: stop). Completed [todo] entries already in the
    file are first moved to their sections (`settle`). A character known only by a glyph name no table maps
    ('<scripts.mordent>') is first matched to a SMuFL glyph, recorded in the [names] of `names_path`; its role
    is then asked unless the profile `fnt` reads it. Returns {'done': n, 'later': n, 'by hand': [lines]}."""
    keys = dict(ROLE_KEYS)
    menu = ', '.join(f"{k} {r}" for k, r in ROLE_KEYS) + ', l later, b back, q quit'
    res = {'done': 0, 'later': 0, 'by hand': []}
    done, later = set(), set()  # (a character answered again counts once)
    placed = {}  # character -> (role, value) answered in this run (b: an answer changed replaces it)
    if settle(path):
        say(f"(completed [todo] entries moved to their sections in {path})")
    chars = list(chars)
    i = 0
    while i < len(chars):
        c = chars[i]
        g = c.guess
        say(f"\n[{i + 1}/{len(chars)}] {c.label}  x{c.count}  font {c.font}"
            + (f"  (sheet page {sheet_pages[i]}, #{i + 1})" if sheet_pages else ''))
        if c.name:
            say(f"  glyph name: {c.name}")
        if c.smufl:
            say(f"  SMuFL: {c.smufl[0]} ({c.smufl[1]})")
        say(f"  drawn: {c.hint_text() or 'no staff nearby'}" + (f"; {c.ink_text()}" if c.ink_text() else ''))
        if names_path is not None and re.match(r'^<.+>$', c.decoded):
            got = _ask_name(c, ask, say)
            if got == 'q':
                break
            if got is None:
                i = max(0, i - 1)
                continue
            if got:
                set_name(names_path, c.decoded[1:-1], got)
                say(f"  -> {c.decoded[1:-1]} = {tables.key(got)} in {names_path}")
                c = chars[i] = renamed(c, got, fnt)
                if c.role:
                    say(f"  read as {c.role[0]}{'' if c.role[1] in (None, '') else ' ' + str(c.role[1])}: done")
                    done.add(c.decoded)
                    i += 1
                    continue
                g = c.guess
            else:
                i += 1
                continue
        if not writable(c):
            line = snippet(Survey(c.font, file=str(path), backend=backend), [c]).strip() or repr(c.decoded)
            say(f"  can't be recorded here ({unwritable_why(c)}); add by hand:\n    {line}")
            res['by hand'].append(line)
            i += 1
            continue
        if c.role:
            say(f"  recorded: {c.role[0]}{'' if c.role[1] in (None, '') else ' ' + str(c.role[1])}  (in doubt)")
        if g:
            say(f"  guess: {g[0]}{'' if g[1] in (None, '') else ' ' + str(g[1])}  ({g[2]})")
        say(f"  role? {menu}")
        a = ask(f"  role{f' [Enter: {g[0]}]' if g else ''}: ").strip()
        if a == 'q':
            break
        if a == 'b':
            i = max(0, i - 1)
            continue
        if a == 'l':
            if c.decoded in placed:  # (answered, then back: taken out of its section)
                _unset(path, c.decoded, placed.pop(c.decoded))
            set_todo(path, c, *(('?', None) if g is None else g[:2]), ok=False, extends=extends, header=header)
            later.add(c.decoded)
            done.discard(c.decoded)
            i += 1
            continue
        role = keys.get(a) or (g[0] if not a and g else None)
        if role is None:
            say("  (one of the letters above)")
            continue
        value = _ask_value(role, g[1] if g and g[0] == role else None, ask, say)
        if value is None:
            continue
        set_entry(path, c, role, value, extends=extends, header=header, replaces=placed.pop(c.decoded, None))
        placed[c.decoded] = (role, value)
        say(f"  -> {role}{'' if value == '' else ' ' + str(value)}")
        done.add(c.decoded)
        later.discard(c.decoded)
        i += 1
    res['done'], res['later'] = len(done), len(later)
    return res


# ---------- a session: what the command line and the GUI work on ----------

@dataclasses.dataclass
class Session:
    """What `ungrave-glyphs` works on for a PDF (`prepare`): the survey `sv` (or the diagnosis `dg` and its
    survey, for a font no family reads), the characters left to define (`unknown`, most frequent first), the
    `doubts`, the measured conventions `conv`, and where answers go: the data file `path` (a family's, in the
    package or with `user` in the user's data folder, `tables.USER`), with `extends`/`header` for a new file,
    `names_path` for glyph names. `font_new`: the answers make the font a family of its own (`settings`
    guessed for its [font] section, `spaces` its blank characters)."""
    pdf: str
    sv: Survey
    dg: Diagnosis = None
    unknown: list = dataclasses.field(default_factory=list)
    doubts: list = dataclasses.field(default_factory=list)
    conv: list = dataclasses.field(default_factory=list)
    path: object = None
    extends: str = None
    header: str = None
    font_new: bool = False
    settings: dict = None
    spaces: list = dataclasses.field(default_factory=list)
    names_path: object = None
    user: bool = False
    fell_back: str = None  # the backend detected, when its tables find no music font
    placed: dict = dataclasses.field(default_factory=dict)  # character -> (role, value) recorded here

    def todo(self):
        """The characters to ask about, in order: the doubtful ones first (their geometric guess as default),
        then the unknown ones the data file doesn't define yet."""
        have = defined(self.path) if self.path is not None else set()
        first = [c for c, _, _ in self.doubts]
        return first + [c for c in self.unknown if c not in first and c.decoded not in have]

    def conventions_writable(self):
        """Whether the measured conventions can go into the data file's [font] section."""
        if self.path is None:
            return False
        if self.path.exists() and 'font' in _toml().loads(self.path.read_text(encoding='utf-8')):
            return True
        # (the user's file of a family that has a [font] section: one is made there, merged over it)
        return self.user and tables.exists(self.path.stem) and bool(tables.own(self.path.stem).get('font'))

    def write_conventions(self):
        """Write the measured conventions to the data file's [font] section; whether they were written."""
        if not self.conv or not self.conventions_writable():
            return False
        if not (self.path.exists() and 'font' in _toml().loads(self.path.read_text(encoding='utf-8'))):
            set_font(self.path, {}, header=self.header)
        for key, v, _, _ in self.conv:
            set_font_setting(self.path, key, v)
        return True

    def write_font(self, settings=None):
        """Give the data file the [font] section that makes the font a family (`settings`, default the guess)."""
        return set_font(self.path, settings or self.settings, self.extends, self.header, blank=self.spaces)

    def record(self, c, role, value):
        """Write the meaning of character `c` (replacing an answer given to it in this session)."""
        set_entry(self.path, c, role, value, extends=self.extends, header=self.header,
                  replaces=self.placed.pop(c.decoded, None))
        self.placed[c.decoded] = (role, value)

    def later(self, c, role=None, value=None):
        """Leave character `c` for later: a [todo] entry with ok = false (the guess, or role and value)."""
        if c.decoded in self.placed:  # (answered, then left for later: taken out of its section)
            _unset(self.path, c.decoded, self.placed.pop(c.decoded))
        g = c.guess
        if role is None:
            role, value = ('?', None) if g is None else g[:2]
        set_todo(self.path, c, role, value, ok=False, extends=self.extends, header=self.header)

    def name(self, c, smufl_char):
        """Record that the unmapped glyph name of `c` ('<scripts.mordent>') is the SMuFL character
        `smufl_char`; returns the character as now read (its `role` set if the profile reads it)."""
        set_name(self.names_path, c.decoded[1:-1], smufl_char)
        return renamed(c, smufl_char, self.sv.fnt)


def renamed(c, got, fnt):
    """Character `c` once its glyph name is known to be the SMuFL character `got`."""
    c = dataclasses.replace(c, decoded=got, smufl=names.smufl_name(got), role=tables.role_of(fnt, got) if fnt else None)
    c.guess = guess(c)
    return c


def prepare(pdf, pages=None, source=None, diagnosis=False, path=None, user=False):
    """The `Session` for a PDF: surveyed with the backend `source` (default: detected), else diagnosed (with
    `diagnosis`, or when no backend's tables find a music font). `path`: the data file for the answers (default:
    the family's, in the user's data folder with `user`)."""
    import pathlib
    where = tables.user_path if user else tables.path
    if user and tables.USER is None:
        raise ValueError("no user data folder (UNGRAVE_DATA is empty)")
    sv = dg = None
    fell_back = None
    if not diagnosis:
        sv = survey(pdf, pages, backend=source)
    if diagnosis or sv.backend is None or not any(f.usage == 'music' for f in sv.fonts.values()):
        fell_back = sv.backend if sv is not None else None
        dg = diagnose(pdf, pages)
        sv = dg.survey
        unknown = dg.unread
        target = where(slug(dg.font)) if dg.font else None
    else:
        unknown = sv.unknown()
        target = where(pathlib.Path(sv.file).stem) if sv.file and sv.file.endswith('.toml') else None
    s = Session(str(pdf), sv, dg, unknown, user=user, fell_back=fell_back)
    s.doubts = doubts(sv) if not dg else []
    s.path = pathlib.Path(path) if path is not None else target
    s.conv = conventions(sv) if not dg else []
    s.extends = dg.family if dg and dg.step == 'near' else None
    # (no PDF name: data files are versioned, the scores often aren't)
    s.header = f"glyph tables for the font {dg.font}: see fonts/tables.py" if dg else \
        (f"your glyph answers for the {s.path.stem} family, merged over ungrave's: see fonts/tables.py"
         if user and s.path is not None else None)
    s.font_new = bool(dg and dg.step in ('near', 'new-family', 'names') and s.path is not None
                      and not (s.path.exists() and 'font' in _toml().loads(s.path.read_text('utf-8'))))
    if s.font_new:
        doc = pymupdf.open(pdf)
        s.settings, s.extends = font_guess(dg, doc)
        s.spaces = _spaces(doc, dg.font, sv.pages)
    # (glyph names no table maps are recorded where the PDF's names are read: Emmentaler's, or the family's)
    s.names_path = where('emmentaler') if sv.backend == 'lilypond' else \
        s.path if (dg and dg.step == 'names') or (sv.fnt is not None and sv.backend == 'generic') else None
    return s


# ---------- command line ----------

def main(argv=None):
    """`ungrave-glyphs` (also `scripts/glyphs.py`); see the module docstring."""
    import argparse
    import pathlib
    import shlex
    import sys
    import tempfile
    ap = argparse.ArgumentParser(
        prog='ungrave-glyphs',
        description="What a PDF's fonts hold, what ungrave reads of them, and the entries to complete for the "
                    "rest (glyph data files: src/ungrave/fonts/data/*.toml).")
    ap.add_argument('pdf')
    ap.add_argument('-p', '--pages', help='page range, e.g. 1-3')
    ap.add_argument('-s', '--source', help='read with this backend (default: detected)')
    ap.add_argument('--all', action='store_true', help='every character of every font')
    ap.add_argument('--sheet', help='write the unknown characters in context to this PDF')
    ap.add_argument('--write', nargs='?', const=True, metavar='FILE',
                    help="append [todo] entries, pre-filled with the guesses, to the tables' data file (or FILE)")
    ap.add_argument('--wizard', action='store_true',
                    help='go through the unknown characters one by one and record the answers in the data file')
    ap.add_argument('--user', action='store_true',
                    help=f"write the answers to your own data folder ({tables.USER}), read over ungrave's, "
                         "instead of the package's data files")
    ap.add_argument('--diagnose', action='store_true', help='strategy for the music font, ignoring the backend')
    a = ap.parse_args(argv)
    pages = None
    if a.pages:
        x, _, y = a.pages.partition('-')
        pages = range(int(x), int(y or x) + 1)
    from .fonts import userdata
    for line in userdata.tidy_if_changed():
        print(f"your glyph data: {line}, now in ungrave's own data: removed")
    s = prepare(a.pdf, pages, a.source, diagnosis=a.diagnose, path=a.write if isinstance(a.write, str) else None,
                user=a.user)
    sv, dg, path = s.sv, s.dg, s.path
    if dg:
        if s.fell_back:
            print(f"{a.pdf}: backend {s.fell_back}, but its tables find no music font: diagnosing\n")
        print(dg.text())
        if a.all:
            print('\n' + report(sv, all_fonts=True))
    elif not a.wizard or a.all:
        print(report(sv, all_fonts=a.all))
        print('\n' + (snippet(sv) or '# nothing unknown in the music fonts'))
    unknown = s.unknown
    dbt = s.doubts
    if dbt:
        print("\ndoubts: read one way by the tables, their shape and place say another:")
        for c, role, g in dbt:
            print(f"  {c.label}  x{c.count}: tables {role[0]} {role[1]}, looks like {g[0]}"
                  f"{'' if g[1] is None else ' ' + str(g[1])} ({g[2]})")
    conv = s.conv
    if conv:
        print("\nconventions measured on the glyphs (font settings, see vector.BASE):")
        for key, v, cur, ev in conv:
            print(f"  {key} = {v}  (now {cur}; {ev})")
        if (a.write or a.wizard) and s.write_conventions():
            print(f"  -> written to the [font] section of {path}")
        elif a.write or a.wizard:
            print("  (to set by hand: the family's data file has no [font] section, or its module sets them)")
    extends, header = s.extends, s.header
    font_new = s.font_new and bool(a.write or a.wizard)
    settings = s.settings
    if a.wizard and path is not None:
        # (characters the file already defines: answered in an earlier run)
        have = defined(path) & {c.decoded for c in unknown}
        if have:
            print(f"\n{len(have)} characters already defined in {path}: skipped")
            unknown = [c for c in unknown if c.decoded not in have]
    if a.wizard and dbt:
        # the doubtful ones first: asked again, the geometric guess as default
        unknown = [c for c, _, _ in dbt] + [c for c in unknown if c not in [d for d, _, _ in dbt]]
    sheet = a.sheet
    if a.wizard and unknown and not sheet:
        sheet = str(pathlib.Path(tempfile.mkdtemp(prefix='ungrave-')) / (pathlib.Path(a.pdf).stem + '.glyphs.pdf'))
    pages_of = None
    if sheet and unknown:
        pages_of = context_sheet(sv, sheet, unknown)
        print(f"\nwrote {sheet}: each character in context, numbered")
    if a.write and not a.wizard:
        if path is None:
            sys.exit("--write: no data file for these tables: give a FILE")
        if font_new:
            set_font(path, settings, extends, header, comment="guessed by ungrave-glyphs: check", blank=s.spaces)
            print(f"\n{path}: [font] " + ', '.join(f"{k} = {v}" for k, v in settings.items()))
        n, skipped = write_todo(unknown, path, extends=extends, header=header)
        print(f"\n{path}: {n} [todo] entries written" + (f"; not writable as [todo] (add by hand, see the lines "
                                                         f"above): {', '.join(c.label for c in skipped)}"
                                                         if skipped else ''))
    if a.wizard:
        if not unknown and not font_new:
            print("\nnothing to define")
            return 0
        if path is None:
            sys.exit("--wizard: no data file for these tables: give one with --write FILE")
        print(f"\n{len(unknown)} characters to define, most frequent first; answers go to {path}")
        if pages_of:
            try:
                if ask_yes(f"open {sheet} to look at them? [Y/n] "):
                    import webbrowser
                    webbrowser.open(pathlib.Path(sheet).resolve().as_uri())
            except (EOFError, KeyboardInterrupt):
                return 1
        try:
            if font_new:
                settings = ask_font(settings, input, print)
                if settings is None:
                    return 1
                s.write_font(settings)
            res = wizard(unknown, path, sheet_pages=pages_of, extends=extends, header=header, names_path=s.names_path,
                         fnt=sv.fnt, backend=sv.backend)
        except (EOFError, KeyboardInterrupt):
            print("\nstopped (answers given so far are saved)")
            return 1
        print(f"\n{res['done']} defined, {res['later']} left for later (ok = false) in {path}")
        if res['by hand']:
            print("to add by hand:\n  " + '\n  '.join(res['by hand']))
        if dg and dg.step == 'reencoded':
            print("\nnext, to make ungrave read this font:\n  " + '\n  '.join(dg.proposal))
        elif dg and dg.step in ('near', 'new-family', 'names'):
            print(f"\n{dg.font} is now the family {path.stem} (its [font] section): ungrave recognises it by name "
                  "and reads it with the generic backend; no Python needed")
        print(f"\nthen convert again: ungrave {shlex.quote(a.pdf)}  (new entries are read at the next start)")
    return 0


def ask_yes(prompt):
    return input(prompt).strip().lower() in ('', 'y', 'yes', 'o', 'oui')


if __name__ == '__main__':
    raise SystemExit(main())
