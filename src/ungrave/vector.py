"""Reading PDFs that draw staff lines, stems and barlines as vector lines and the music symbols as
glyphs of a music font (MuseScore, Finale, Sibelius...): staves, systems, notes, rests, beams, ties
and slurs, lyrics, texts, dynamics, staff labels and groups, up to the per-staff dicts that
`common.build` assembles into measures.

What differs between programs (glyph tables, symbol encodings, how to tell stems from barlines, voices,
placement habits) is a font profile `fnt` (see `profile`), given by each backend module. All tolerances
are in staff spaces (`sp`), measured from the staff lines.
"""
import collections
import copy
import functools
import itertools
import re
import types
from fractions import Fraction as F

import pymupdf

from . import common
from .common import (Glyph, Beam, near, set_beam_types, apply_tuplet, align_lyrics, read_hairpins,
                     build, single_voice_runs, fix_ties, to_music21, write_musicxml, page_layout)

# the dynamics a text span may spell (ITALIC_DYNAMICS)
# gradual dynamics written as words ("cresc. - - -", "(dim.)"): placed like dynamics, under their own staff
DYNAMIC_TEXT = re.compile(r'^\(?(?:cresc(?:endo)?|decresc(?:endo)?|dim(?:inuendo)?)\.?\)?$', re.I)
DYNAMIC_WORD = re.compile(r'^(?:p{1,4}|f{1,4}|mp|mf|sf|sfz|sffz|sfp|fp|fz|rf|rfz)$')
ARC_KEYS = itertools.count(1)
ELISIONS = '\u203f\ue550\ue551\ue552'  # the tie under two syllables on one note: Unicode's, SMuFL's three widths
# A fill whose RGB components are all under this is black: printers and publishers write black as 0.004 grey (PrimoPDF) or
# (0.011, 0.015, 0.022); marks written on a page by hand were 0.29.
NEAR_BLACK = 0.1
C_CLEF_BY_LINE = {1: 'soprano', 2: 'mezzo', 3: 'alto', 4: 'tenor', 5: 'baritone'}
# MusicXML dynamics
VALID_DYNAMICS = {'pppppp', 'ppppp', 'pppp', 'ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff', 'ffff', 'fffff', 'ffffff',
                  'fp', 'fz', 'pf', 'rf', 'rfz', 'sf', 'sfp', 'sfpp', 'sfz', 'sfzp', 'sffz', 'n'}

# Defaults of a font profile: the glyph tables of a music font and the drawing conventions of a program.
BASE = types.SimpleNamespace(
    NOTEHEADS={}, RESTS={}, ACCID={}, ACC_PAREN='', CLEFS={}, C_CLEF_BY_LINE=C_CLEF_BY_LINE,
    TIME_DIGITS={}, TIME_SYMBOLS={}, FLAGS={}, DOT='\0', TUPLET_DIGITS={}, TREMOLOS={},
    ARTIC={}, DYN={}, IGNORED=set(), MET_NOTES={}, MET_DOT='\0',
    NOTES={},            # notes drawn as one glyph: char -> (head, 'up' | 'down'), read as a notehead and a stem
    BRACE_GLYPHS='',     # brace/bracket glyphs joining the staves of a system
    REPEAT_DOTS='',      # dots of a repeat barline, when not the augmentation dot (SMuFL repeatDot)
    FLAG_AT_HEAD=False,  # a flag glyph's origin is its note's head, not the stem's tip (Encore's font)
    STROKED_ARCS=False,  # ties and slurs are stroked curves, drawn in pieces (Encore: two halves, each stroked twice)
    REPEAT_PAIRS='',     # one glyph drawing both dots of a repeat barline (Encore's '{')
    LINE_GLYPHS='',      # glyphs drawing straight lines (Encore's staves, stems, barlines): their ink is read as lines
    HEAD_SHAPES={},      # notehead char -> its shape when not the usual one (MusicXML <notehead>: 'x', 'diamond'...)
    BRACKET_ENDS='',     # the hooks at the ends of a bracket: known glyphs, joining nothing (their box may be a
                         # line-height text box reaching the next system)
    CLEF8='',            # glyph of a separate '8' under a clef (octave clef)
    TIME_PLUS='',        # glyph of the '+' of an additive time signature (2+3+2/8)
    TIME_DIGIT_DY=0,     # sp: a time-signature digit's origin below its center (LilyPond: 1, the baseline)
    TIME_SYMBOL_DY=0,    # sp: a time symbol's (C, cut C) origin below the staff's middle line (NoteWorthy: 1)
    LYRIC_GAP_SPLIT=None,  # em: a gap this wide between two characters of a lyric span splits it (MuseScore)
    SLUR_TIPS=False,     # an arc between equal pitches with its tips placed like a slur's is one (MuseScore)
    LYRIC_HYPHEN_SPLIT=False,  # every '-' in a lyric span after a letter ends a syllable (Finale sets close
                         # syllables without spaces: "vis-ce-ra"); else a '-' inside a span is text
    LYRIC_DASH_HYPHEN=False,  # a syllable ending in '-' is hyphenated (Capella); else the '-' is text (MuseScore)
    LYRIC_WORD_SPACE=None,  # em: two syllables of a row closer than this, no hyphen drawn between them, are one
                         # word (LilyPond: words at least 0.173 em apart, a word's pieces too close for a hyphen
                         # 0.03-0.15); None: a gap alone never joins syllables (MuseScore sets words as close)
    TEXT_SYMBOLS=None,   # regex: text spans made only of symbols set in a text font (e.g. dynamics letters)
    TEXT_SYMBOL_MAP={},  # their characters -> characters of the tables
    TEXT_SYMBOL_FONTS=(),  # only spans of these fonts (names without subset prefix); () = any font
    TEXT_SYMBOL_FONT='(text symbols)',  # the font name given to them
    ITALIC_DYNAMICS=True,  # a span of an italic text font spelling exactly a dynamic (f, mf, sfz...) is one
    MET_FONTS=(),        # metronome notes (MET_NOTES) only in these fonts (letters in a text font); () = any
    DOT_IN_BOX=None,     # (left, right) of the drawn dot, in font sizes left of its box's right end (Capella)
    BRACE_HEIGHT=None,   # brace glyph height / font size, origin at its bottom (None: use the glyph bbox)
    DYN_EXTRA='',        # glyphs that may be part of a dynamic run without naming it (e.g. parentheses)
    PLACED={},           # {page index: {(font, x, y): character}}: pages read by their glyphs' shapes (`shapes.decode_page`)
    decode=None,         # (glyph character, font name) -> character of the tables (None: as is)
    extra_fonts=(),      # names of other fonts whose glyphs are music symbols too
    music_fonts_by_heads=0,  # n > 0: also every font with at least n noteheads (font names vary per PDF)
    text_tuplets=True,   # italic digits that aren't measure numbers are tuplet numbers
    verticals=None,      # (vl, staves, sp, mus, fnt) -> (stems, barlines); None: barlines are thicker lines
    voices=None,         # (st, sdata, sp, log, where) -> assign 'voice' to chords/rests; None: `layer_voices`
    dyn_above_bias=0,    # a dynamic goes to the nearest staff, the one above it counting this many sp nearer
    text_filter=None,    # text span -> False to drop it (e.g. symbols of another font)
)


def profile(base=BASE, **kw):
    """A font profile: `base` with some attributes replaced."""
    return types.SimpleNamespace(**dict(vars(base), **kw))


class MStaff(common.Staff):
    """A staff: bottom line `yb`, staff space `sp`. A one-line staff (`lines` 1: percussion) is a five-line
    staff whose middle line is its line, so that positions, the centre and the area of the staff read as
    usual; its barlines need only cross its line (`bar0`/`bar1`)."""
    def __init__(self, yb, x0, x1, sp, lines=5):
        super().__init__(yb, x0, x1)
        self.sp = sp
        self.top = yb - 4 * sp
        self.lines = lines

    @property
    def bar0(self):
        """Highest point a barline of the staff must reach (its top line)."""
        return self.top if self.lines == 5 else self.center - 0.5 * self.sp

    @property
    def bar1(self):
        """Lowest point a barline of the staff must reach (its bottom line)."""
        return self.yb if self.lines == 5 else self.center + 0.5 * self.sp

    @property
    def center(self):
        return self.yb - 2 * self.sp

    def dist(self, y):
        """Vertical distance from y to the staff (0 inside)."""
        return max(self.top - y, y - self.yb, 0)


class Arc:
    """A tie or slur: filled lens shape; (xa, ya) and (xb, yb) are its two tips."""

    def __init__(self, d):
        # the tips: leftmost and rightmost on-curve points (the shape may start with a short end cap,
        # Capella; control points are left out, they can reach beyond the tips)
        pts = [p for it in d["items"] for p in (it[1], it[-1]) if hasattr(p, 'x')]
        a, b = min(pts, key=lambda p: p.x), max(pts, key=lambda p: p.x)
        self.xa, self.ya, self.xb, self.yb = a.x, a.y, b.x, b.y
        self.rect = d["rect"]

    @classmethod
    def of_pieces(cls, pieces):
        """An arc stroked in pieces (`stroked_arcs`): its tips are the outermost ends of its pieces."""
        self = cls.__new__(cls)
        pts = [p for d in pieces for it in d["items"] for p in (it[1], it[-1]) if hasattr(p, 'x')]
        a, b = min(pts, key=lambda p: p.x), max(pts, key=lambda p: p.x)
        self.xa, self.ya, self.xb, self.yb = a.x, a.y, b.x, b.y
        self.rect = pymupdf.Rect(pieces[0]["rect"])
        self.pieces = [pymupdf.Rect(d["rect"]) for d in pieces]
        for d in pieces[1:]:
            self.rect |= d["rect"]
        return self


def stroked_arcs(draws):
    """Ties and slurs drawn as stroked curves in pieces (Encore: each arc in two halves meeting end to end, each
    stroked twice, the copy a little higher): pieces with the same extent (copies) or sharing an end point are one
    arc. Returns [Arc]."""
    def ends(d):
        its = [it for it in d["items"] if it[0] in ('c', 'l')]
        return (its[0][1], its[-1][-1]) if its else ()
    pieces = [d for d in draws if d["type"] == 's' and any(it[0] == 'c' for it in d["items"])
              and (d.get("dashes") or "[] 0").strip().startswith("[]")]
    parent = list(range(len(pieces)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, a in enumerate(pieces):
        ra, ea = a["rect"], ends(a)
        for j in range(i + 1, len(pieces)):
            b = pieces[j]
            rb, eb = b["rect"], ends(b)
            copy = abs(ra.x0 - rb.x0) < 0.5 and abs(ra.x1 - rb.x1) < 0.5 and ra.y0 < rb.y1 + 0.5 and rb.y0 < ra.y1 + 0.5
            joint = any(abs(p.x - q.x) < 0.5 and abs(p.y - q.y) < 1.0 for p in ea for q in eb)
            if copy or joint:
                parent[root(i)] = root(j)
    groups = collections.defaultdict(list)
    for i, d in enumerate(pieces):
        groups[root(i)].append(d)
    return [Arc.of_pieces(g) for g in groups.values()]


def dashed_arcs(arcs):
    """A dashed slur drawn as a filled shape per dash (an editor's slur, Sibelius): four or more short arcs of about one
    length, each starting where the one before ends but for a gap shorter than a dash, at about its height, are one arc,
    from the first one's left tip to the last one's right tip. Returns the arcs, the dashes replaced by their slurs."""
    if len(arcs) < 4:
        return arcs
    short = sorted((a for a in arcs if 0.5 < a.xb - a.xa < 4), key=lambda a: a.xa)
    used, out = set(), []
    for i, a in enumerate(short):
        if id(a) in used:
            continue
        chain = [a]
        for b in short[i + 1:]:
            e = chain[-1]
            size = e.xb - e.xa
            if b.xa - e.xb > size:
                break
            # (a dash's tips may be either corner of its ends: a dash's length of tolerance in height, twice near the
            # ends of a short steep slur)
            if id(b) not in used and b.xa > e.xb and abs(b.ya - e.yb) < size and (b.xb - b.xa) > 0.4 * size:
                chain.append(b)
        if len(chain) >= 4:
            used.update(id(b) for b in chain)
            whole = Arc.__new__(Arc)
            whole.xa, whole.ya, whole.xb, whole.yb = a.xa, a.ya, chain[-1].xb, chain[-1].yb
            whole.rect = pymupdf.Rect(a.rect)
            for b in chain[1:]:
                whole.rect |= b.rect
            whole.dashed = True
            out.append(whole)
    return [a for a in arcs if id(a) not in used] + out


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


class Erased:
    """What is painted over on a page by the eraser of a PDF annotation program: thick opaque white strokes, at least
    `WIDTH` pt wide, hide what was drawn before them (measures crossed out, replaced by another page's)."""
    WIDTH = 8

    def __init__(self, page):
        self.strokes = []  # (seqno, half width, points along the stroke)
        for d in common.page_drawings(page):
            if d["type"] == 's' and d.get("color") and min(d["color"]) > 0.97 and (d["width"] or 0) >= self.WIDTH \
                    and d.get("stroke_opacity", 1) > 0.97 and all(it[0] in 'lc' for it in d["items"]):
                pts = []
                for it in d["items"]:
                    a, b = it[1], it[-1]
                    n = max(1, int(abs(b - a) / (0.2 * d["width"])) + 1)
                    pts += [(a.x + (b.x - a.x) * k / n, a.y + (b.y - a.y) * k / n) for k in range(n + 1)]
                self.strokes.append((d["seqno"], d["width"] / 2, pts))
        self.seq = {}
        if self.strokes:
            for s in page.get_texttrace():
                for c in s["chars"]:
                    k = (round(c[2][0], 1), round(c[2][1], 1))
                    self.seq[k] = max(self.seq.get(k, 0), s["seqno"])

    def __bool__(self):
        return bool(self.strokes)

    def at(self, x, y, seqno=-1):
        """Whether the point is painted over by a stroke drawn after `seqno`."""
        return any(n > seqno and any((x - px) ** 2 + (y - py) ** 2 < r * r for px, py in pts) for n, r, pts in self.strokes)

    def char(self, c):
        x, y = c["origin"]
        n = next((self.seq[k] for dx in (0, -0.1, 0.1) for dy in (0, -0.1, 0.1)
                  for k in [(round(x + dx, 1), round(y + dy, 1))] if k in self.seq), -1)
        return self.at((x + c["bbox"][2]) / 2, y, n)

    def share(self, x0, y0, x1, y1, seqno=-1):
        """The share of a line that is painted over."""
        n = max(4, int(max(abs(x1 - x0), abs(y1 - y0)) / 4))
        return sum(self.at(x0 + (x1 - x0) * (k + 0.5) / n, y0 + (y1 - y0) * (k + 0.5) / n, seqno) for k in range(n)) / n

    def drawing(self, d):
        """Whether a drawing is hidden: most of it, or all of a long horizontal line (a staff line partly painted over
        stays whole, for its staff)."""
        r = d["rect"]
        y = (r.y0 + r.y1) / 2
        if r.width > 5 * r.height:
            return self.share(r.x0, y, r.x1, y, d["seqno"]) > (0.97 if r.width > 100 else 0.5)
        x = (r.x0 + r.x1) / 2
        return self.share(x, r.y0, x, r.y1, d["seqno"]) > 0.5

    def barlines(self, hl, vl):
        """`vl` without the barlines that close a painted-over stretch of the staves (the music left begins after it: no
        empty measure before)."""
        out = []
        for v in vl:
            x, y0, y1, _ = v
            lines = [h for h in hl if y0 - 0.5 <= h[2] <= y1 + 0.5 and h[0] - 1 <= x <= h[1] + 1]
            if len(lines) >= 5 and x > min(h[0] for h in lines) + 5 and x < max(h[1] for h in lines) - 2 \
                    and self.share(x - 4, y0, x - 4, y1) > 0.8:
                continue
            out.append(v)
        return out


def read_page(page, fnt):
    """Glyphs of the music font, text spans, and the vector shapes of one page."""
    raw = page.get_text("rawdict")
    erased = Erased(page)
    if erased:
        for b in raw["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    kept = [c for c in s["chars"] if not erased.char(c)]
                    if kept and len(kept) < len(s["chars"]):
                        s["bbox"] = (min(c["bbox"][0] for c in kept), s["bbox"][1],
                                     max(c["bbox"][2] for c in kept), s["bbox"][3])
                    s["chars"] = kept
    placed = fnt.PLACED.get(page.number)
    if placed:
        from .fonts import outlines
    glyphs, spans, hyphens = [], [], []
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if not s["chars"]:
                    continue
                txt = "".join(c["c"] for c in s["chars"])
                spans.append(dict(font=s["font"], size=round(s["size"], 1), text=txt,
                                  x0=s["bbox"][0], x1=s["bbox"][2], y=s["chars"][0]["origin"][1],
                                  top=s["bbox"][1], flags=s["flags"],
                                  chars=[(c["c"], c["origin"][0], c["bbox"][2]) for c in s["chars"]]))
                if abs(l["dir"][0]) < 0.1 and txt.strip():
                    # (written upwards beside a bracket, "Coro I": its height is its middle's)
                    spans[-1].update(upwards=True, y=(s["bbox"][1] + s["bbox"][3]) / 2 + 0.3 * spans[-1]["size"])
                for c in s["chars"]:
                    ch = None
                    if placed:
                        ch = outlines.find(placed, s["font"].split('+')[-1], *c["origin"])
                        if ch == '\u2010':
                            # the hyphen between two syllables, drawn in the music font: a line, as elsewhere
                            x, size = c["origin"][0], s["size"]
                            hyphens.append((x, x + 0.24 * size, c["origin"][1] - 0.21 * size, 0.05 * size))
                            continue
                    if ch is None:
                        ch = fnt.decode(c["c"], s["font"]) if fnt.decode else c["c"]
                    x, bb = c["origin"][0], c["bbox"]
                    if fnt.DOT_IN_BOX and ch == fnt.DOT:
                        # the dot is drawn at the right end of a wide box whose origin is at the note
                        x = bb[2] - fnt.DOT_IN_BOX[0] * s["size"]
                        bb = (x, bb[1], bb[2] - fnt.DOT_IN_BOX[1] * s["size"], bb[3])
                    size = s["size"]
                    if fnt.BRACE_HEIGHT and ch in fnt.BRACE_GLYPHS and s.get("ascender", 0) - s.get("descender", 0) > 0.5:
                        # (a brace stretched to its staves is taller than wide: the span's size is the mean of both
                        # scales, the height of the character's box over the font's line height the vertical one)
                        size = (bb[3] - bb[1]) / (s["ascender"] - s["descender"])
                    glyphs.append(Glyph(ch, x, c["origin"][1], size, s["font"], bb))
    if fnt.TEXT_SYMBOLS:
        # symbols set as text (dynamics letters in a text font: Capella, Sibelius's OpusText): glyphs
        tsym = re.compile(fnt.TEXT_SYMBOLS)
        for s in spans:
            fname = s["font"].split('+')[-1]
            if tsym.match(s["text"].strip()) and fname not in fnt.extra_fonts \
                    and (not fnt.TEXT_SYMBOL_FONTS or fname in fnt.TEXT_SYMBOL_FONTS
                         or (fnt.ITALIC_DYNAMICS and s["flags"] & 2 and DYNAMIC_WORD.match(s["text"].strip()))):
                s["symbols"] = True
                for c, x, xe in s["chars"]:
                    if c.strip():
                        glyphs.append(Glyph(fnt.TEXT_SYMBOL_MAP.get(c, c), x, s["y"], s["size"], fnt.TEXT_SYMBOL_FONT,
                                            (x, s["y"] - s["size"], xe, s["y"])))
    musfonts = music_fonts(glyphs, fnt)
    mus, seen = [], set()
    for g in glyphs:
        if g.font in musfonts:
            # a symbol drawn twice at one place (Capella: clef, key and time of the piano staves) is one
            # symbol; a notehead or rest drawn twice belongs to two voices (Finale, Capella)
            k = (g.c, round(g.x, 2), round(g.y, 2))
            if g.c not in fnt.NOTEHEADS and g.c not in fnt.RESTS and k in seen:
                continue
            seen.add(k)
            mus.append(g)
    texts = [s for s in spans if s["font"] not in musfonts and s["text"].strip()
             and not s.get("symbols")
             and (not fnt.text_filter or fnt.text_filter(s))]
    # a metronome note (and its dot) drawn in the music font, beside the text "= 60" (Capella): a text of its own,
    # for the metronome marks; not where the tables give the character a role on the staff
    from .fonts import tables
    staff_chars = tables.known(fnt, tables.STAFF_ROLES)
    met = [g for g in mus if (g.c in fnt.MET_NOTES or g.c == fnt.MET_DOT) and g.c not in staff_chars
           and (not fnt.MET_FONTS or g.font.split('+')[-1] in fnt.MET_FONTS)]
    if met:
        mus = [g for g in mus if g not in met]
        for g in met:
            # (a text set around it, blanks where it stands, "Slowly (    60)": split there)
            gx = (g.bbox[0] + g.bbox[2]) / 2
            inside = [s for s in texts if abs(s["y"] - g.y) < 2 and s["x0"] < gx < s["x1"]]
            for s in inside:
                texts.remove(s)
                for part in (c for c in s["chars"] if (c[1] + c[2]) / 2 < gx), \
                        (c for c in s["chars"] if (c[1] + c[2]) / 2 >= gx):
                    part = list(part)
                    while part and not part[0][0].strip():
                        part.pop(0)
                    while part and not part[-1][0].strip():
                        part.pop()
                    if part:
                        texts.append(dict(s, text=''.join(c[0] for c in part), x0=part[0][1], x1=part[-1][2],
                                          chars=part))
            texts.append(dict(font=g.font, size=round(g.size, 1), text=g.c, x0=g.bbox[0], x1=g.bbox[2], y=g.y,
                              flags=0, chars=[(g.c, g.x, g.bbox[2])], music=True))
    # glyphs drawing straight lines (Encore: staff lines, stems, barlines): their ink, as lines
    ghl, gvl = [], []
    if fnt.LINE_GLYPHS:
        lg = [g for g in mus if g.c and g.c in fnt.LINE_GLYPHS]
        made = glyph_lines(page, lg, fnt)
        mus = [g for g in mus if id(g) not in made[0]]
        ghl, gvl = made[1], made[2]
    hl, vl, beams, arcs, boxes, hooks, dashed, squares = [], [], [], [], [], [], [], []
    slant = []  # slanted hairlines: pieces of a beam drawn as a bundle (see hairline_beams)
    flat, ticks = [], []  # horizontal lines and short vertical ones drawn alone: bracket halves and hooks
    vdashed = []  # dashed vertical lines: barlines between the staves (tick_barlines), never stems
    strokes = []  # short steep lines drawn alone (figured bass: the slash of a 6)
    drawings = [d for d in common.page_drawings(page) if not (erased and erased.drawing(d))]
    for d in drawings:
        kinds = {it[0] for it in d["items"]}
        if d["type"] == 's':
            if [it[0] for it in d["items"]] == ['l', 'l']:
                # tuplet bracket half: a line with a vertical hook at its outer end
                hooks.append(d["rect"])
            elif [it[0] for it in d["items"]] == ['l']:
                a, b = d["items"][0][1], d["items"][0][2]
                if 3 < abs(b.x - a.x) < 80 and 0.01 < abs(b.y - a.y) < 0.3 * abs(b.x - a.x):
                    # a slanted bracket half drawn alone, its hook apart (Sibelius); only used next to a
                    # tuplet number (horizontal ones are ledger lines, hyphens...)
                    hooks.append(d["rect"])
                elif 3 < abs(b.x - a.x) < 80 and abs(b.y - a.y) <= 0.01:
                    flat.append((a, b, d["rect"]))  # a bracket half if a hook touches one end (below)
                elif abs(b.x - a.x) <= 0.01 and 1 < abs(b.y - a.y) < 10:
                    ticks.append((a, b))
                elif 1 < abs(b.x - a.x) < 12 and 0.3 * abs(b.x - a.x) < abs(b.y - a.y) < 12:
                    strokes.append((a.x, a.y, b.x, b.y))  # short and steep: a figure's slash (6 slashed), a grace
                    # note's (acciaccatura)
            if [it[0] for it in d["items"]] == ['l', 'l', 'l']:
                # square bracket (Finale sub-group): vertical line with a hook at each end
                squares.append(d["rect"])
            is_dashed = not (d.get("dashes") or "[] 0").strip().startswith("[]")
            for it in d["items"]:
                if it[0] == 'l':
                    a, b = it[1], it[2]
                    if is_dashed:
                        if abs(a.y - b.y) < 0.01:
                            dashed.append((min(a.x, b.x), max(a.x, b.x), a.y))
                        elif abs(a.x - b.x) < 0.01:
                            vdashed.append((a.x, min(a.y, b.y), max(a.y, b.y), d["width"] or 0))
                    elif abs(a.y - b.y) < 0.01 and abs(a.x - b.x) > 0.01:
                        hl.append((min(a.x, b.x), max(a.x, b.x), a.y, d["width"] or 0))
                    elif abs(a.x - b.x) < 0.01 and abs(a.y - b.y) > 0.01:
                        vl.append((a.x, min(a.y, b.y), max(a.y, b.y), d["width"] or 0))
                    elif (d["width"] or 0) < 0.1:
                        a, b = sorted((a, b), key=lambda q: q.x)
                        slant.append((a.x, a.y, b.x, b.y, d["width"] or 0))
                elif it[0] in ('re', 'qu'):
                    boxes.append(d["rect"])
        elif 'f' in d["type"] and d.get("fill") and len(d["fill"]) == 3 and max(d["fill"]) < NEAR_BLACK:
            r = d["rect"]
            if kinds == {'re'} and len(d["items"]) == 1 and (
                    (min(r.width, r.height) < 0.8 and max(r.width, r.height) > 4 * min(r.width, r.height))
                    or (r.width < 1.2 and r.height > 8 * r.width) or (r.width < 4 and r.height > 5 * r.width)):
                # a thin filled rectangle is a line (Capella stems and barlines; LilyPond 2.12's barlines,
                # 0.84 pt: a tall narrow one is never a beam; nor is the thick line of a final barline,
                # Capella 1.8 pt, LilyPond 2.9 pt)
                if r.height > r.width:
                    vl.append(((r.x0 + r.x1) / 2, r.y0, r.y1, r.width))
                else:
                    hl.append((r.x0, r.x1, (r.y0 + r.y1) / 2, r.height))
                continue
            if 'c' in kinds or (kinds == {'l'} and len(d["items"]) >= 10 and all(
                    abs(a[2].x - b[1].x) < 1e-3 and abs(a[2].y - b[1].y) < 1e-3
                    for a, b in zip(d["items"], d["items"][1:]))):
                # (a curve flattened into one polyline of many points, by a PostScript driver: beams are
                # polygons of 4 points)
                arcs.append(Arc(d))
            elif kinds <= {'l', 're', 'qu'}:
                # one path may hold several beams (Finale: two rectangles): one polygon per subpath
                subs = []
                for it in d["items"]:
                    if it[0] == 'l':
                        a, b = (it[1].x, it[1].y), (it[2].x, it[2].y)
                        if subs and subs[-1][0] == 'l' and abs(subs[-1][1][-1][0] - a[0]) < 1e-3 \
                                and abs(subs[-1][1][-1][1] - a[1]) < 1e-3:
                            subs[-1][1].extend([a, b])
                        else:
                            subs.append(('l', [a, b]))
                    elif it[0] == 're':
                        q = it[1]
                        subs.append(('re', [(q.x0, q.y0), (q.x1, q.y0), (q.x1, q.y1), (q.x0, q.y1)]))
                    else:
                        q = it[1]
                        subs.append(('qu', [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]))
                polys = [pts for _, pts in subs]
                for pts in polys:
                    # dedupe consecutive points of the closed polyline
                    pp = []
                    for p in pts:
                        if not pp or abs(pp[-1][0] - p[0]) > 1e-3 or abs(pp[-1][1] - p[1]) > 1e-3:
                            pp.append(p)
                    r = d["rect"] if len(polys) == 1 else pymupdf.Rect(
                        min(p[0] for p in pp), min(p[1] for p in pp), max(p[0] for p in pp), max(p[1] for p in pp))
                    beams.append(Beam(r, pp))
    breves, used = drawn_breves(hl, vl, mus, fnt)
    if breves:
        mus, glyphs = mus + breves, glyphs + breves
        hl, vl = [l for l in hl if l not in used], [l for l in vl if l not in used]
        flat = [f for f in flat if not any(abs(f[0].y - g.y) < g.size and g.bbox[0] - 1 < f[2].x0
                                           and f[2].x1 < g.bbox[2] + 1 for g in breves)]
        # (a dash typed inside the shape is part of its drawing)
        texts = [t for t in texts if t["text"].strip(' -') or not all(
            any(g.bbox[0] - 1 < x and xe < g.bbox[2] + 1 and abs(t["y"] - g.y) < 0.25 * g.size for g in breves)
            for c, x, xe in t["chars"] if c.strip())]
    # a horizontal bracket half drawn alone, with its hook (a short vertical line) touching one of its ends
    for a, b, r in flat:
        if any(abs(t[0].x - e.x) < 0.5 and min(abs(t[0].y - e.y), abs(t[1].y - e.y)) < 0.5
               for t in ticks for e in (a, b)):
            hooks.append(r)
    if fnt.STROKED_ARCS:
        sa = stroked_arcs(drawings)
        arcs += sa
        # (a tie's body may be filled too, a rectangle along a stroked piece, end to end: not a beam)
        beams = [b for b in beams if not any(abs(r.x0 - b.x0) < 1 and abs(r.x1 - b.x1) < 1
                                             and r.y0 - 1 <= b.y0 and b.y1 <= r.y1 + 1 for a in sa for r in a.pieces)]
    arcs = dashed_arcs(arcs)
    hl += hyphens
    hb, hl = hairline_beams(hl, slant)
    beams = merge_beam_pieces(beams + hb)
    hl, vl = merge_hairlines(hl), [(x, y0, y1, w) for y0, y1, x, w in merge_hairlines([(y0, y1, x, w) for x, y0, y1, w in vl])]
    if erased:
        vl = erased.barlines(hl, vl)
    if ghl or gvl:
        hl += merge_collinear(ghl)
        vl += [(x, y0, y1, w) for y0, y1, x, w in merge_collinear([(y0, y1, x, w) for x, y0, y1, w in gvl])]
    return dict(mus=mus, glyphs=glyphs, musfonts=musfonts, texts=texts, hl=hl, vl=vl, beams=beams, arcs=arcs, boxes=boxes, hooks=hooks, dashed=dashed, vdashed=vdashed, squares=squares, strokes=strokes,
                width=page.rect.width, height=page.rect.height)


def drawn_breves(hl, vl, mus, fnt):
    """Breves drawn with lines, |=|, not with the music font (a Capella score's final notes): two thick level bars, one
    above the other, between two thin vertical lines reaching beyond both (one may go on as a stem: two mirrored
    ones side by side are a final note). (their glyphs, as the font's breve; the lines they are made of).
    Proportions in the distance between the bars, a little under a staff space."""
    char = next((c for c, kind in fnt.NOTEHEADS.items() if kind == 'breve'), None)
    heads = [g for g in mus if g.c in fnt.NOTEHEADS]
    if char is None or not heads:
        return [], set()
    out, used = [], set()
    bars = sorted((l for l in hl if l[3] > 0.5 and l[1] - l[0] < 30), key=lambda l: l[2])
    for i, a in enumerate(bars):
        for b in bars[i + 1:]:
            gap = b[2] - a[2]
            if gap > a[1] - a[0]:
                break
            if not (1.5 * gap < a[1] - a[0] < 3.5 * gap and abs(a[3] - b[3]) < 0.1 * a[3] and a[3] < 0.6 * gap
                    and abs(a[0] - b[0]) < 0.1 * gap and abs(a[1] - b[1]) < 0.1 * gap):
                continue
            sides = [[v for v in vl if abs(v[0] - x) < 0.15 * gap and v[3] < 0.5 * a[3]
                      and 0.3 * gap < a[2] - v[1] and 0.3 * gap < v[2] - b[2] and v[2] - v[1] < 8 * gap]
                     for x in (min(a[0], b[0]), max(a[1], b[1]))]
            if not all(sides):
                continue
            x0, x1, y = sides[0][0][0], sides[1][0][0], (a[2] + b[2]) / 2
            like = min(heads, key=lambda g: abs(g.y - y) + 0.1 * abs(g.x - x0))  # (its staff's size)
            out.append(Glyph(char, x0, y, like.size, like.font, (x0, y - like.size / 2, x1, y + like.size / 2)))
            used.update([a, b], *sides)
    return out, used


def merge_beam_pieces(beams):
    """Beams drawn as one piece per pair of stems (NoteWorthy: a beam over three notes is two polygons meeting at
    the middle stem): pieces meeting end to end, with the same height there and the same slope, are one beam.
    Otherwise the middle note counts the beam twice (it ends there and starts again)."""
    def edge(r, x):
        ys = r._ys_at(x)
        return (min(ys), max(ys)) if ys else (r.y0, r.y1)

    def slope(r):
        (t0, _), (t1, _) = edge(r, r.x0), edge(r, r.x1)
        return (t1 - t0) / max(0.01, r.x1 - r.x0)
    beams = sorted(beams, key=lambda r: r.x0)
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(beams):
            for j, b in enumerate(beams):
                if i == j or abs(b.x0 - a.x1) > 0.6 or a.x1 - a.x0 < 1 or b.x1 - b.x0 < 1:
                    continue
                (at, ab), (bt, bb) = edge(a, a.x1), edge(b, b.x0)
                th = max(ab - at, bb - bt, 0.1)
                if abs(at - bt) < 0.25 * th and abs(ab - bb) < 0.25 * th and abs(slope(a) - slope(b)) < 0.05:
                    (t0, b0), (t1, b1) = edge(a, a.x0), edge(b, b.x1)
                    pts = [(a.x0, t0), (b.x1, t1), (b.x1, b1), (a.x0, b0)]
                    m = common.Beam(pymupdf.Rect(a.x0, min(t0, t1, a.y0, b.y0), b.x1, max(b0, b1, a.y1, b.y1)), pts)
                    beams = [r for k, r in enumerate(beams) if k not in (i, j)] + [m]
                    changed = True
                    break
            if changed:
                break
    return beams


def hairline_beams(hl, slant):
    """(beams, hl): beams drawn as bundles of parallel hairlines (horizontal ones in `hl`, slanted ones in
    `slant`: (x0, y0, x1, y1, width)), at least 1 pt thick, as polygons; the other horizontal lines."""
    segs = [(x0, y, x1, y, w) for x0, x1, y, w in hl if w < 0.1] + slant
    groups = collections.defaultdict(list)
    for s_ in segs:
        groups[(round(s_[0], 1), round(s_[2], 1), round(s_[3] - s_[1], 1))].append(s_)
    beams, used = [], set()
    for ss in groups.values():
        ss.sort(key=lambda s_: s_[1])
        run = [ss[0]]
        for s_ in ss[1:] + [None]:
            if s_ is not None and s_[1] - run[-1][1] <= 1.5 * max(s_[4], run[-1][4]) + 1e-3:
                run.append(s_)
                continue
            w = run[0][4] / 2
            if run[-1][1] - run[0][1] + 2 * w >= 1:
                a, b = run[0], run[-1]
                pts = [(a[0], a[1] - w), (a[2], a[3] - w), (b[2], b[3] + w), (b[0], b[1] + w)]
                beams.append(Beam(pymupdf.Rect(min(a[0], b[0]), min(p[1] for p in pts), max(a[2], b[2]),
                                               max(p[1] for p in pts)), pts))
                used.update(id(r) for r in run)
            run = [s_]
    return beams, [l for l in hl if l[3] >= 0.1] + \
        [(s_[0], s_[2], s_[1], s_[4]) for s_ in segs if s_[1] == s_[3] and id(s_) not in used]


def bar_contours(ops):
    """The contours of a glyph's outline (page coordinates) that are thin axis-aligned bars: [(x0, y0, x1, y1)], or
    None when any contour is something else (a glyph drawing more than lines)."""
    from .fonts.shapes import _contours
    out = []
    for poly in _contours(ops):
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        thin, long_ = sorted((x1 - x0, y1 - y0))
        tol = 0.02 * long_ + 0.02
        # (every point on the box's outline: a rectangle; at least 4 times as long as thick)
        if long_ < 4 * max(thin, 0.01) or not all(min(abs(x - x0), abs(x - x1), abs(y - y0), abs(y - y1)) < tol
                                                  for x, y in poly):
            return None
        out.append((x0, y0, x1, y1))
    return out or None


def glyph_lines(page, glyphs, fnt):
    """Lines drawn by glyphs (`LINE_GLYPHS`: Encore's staff lines, stems, barlines), from their ink (the embedded font
    program, `fonts.outlines`): (ids of the glyphs read as lines, horizontal lines [(x0, x1, y, width)], vertical
    lines [(x, y0, y1, width)]). A glyph whose ink isn't thin bars only, or can't be read, stays a glyph."""
    if not glyphs:
        return set(), [], []
    from .fonts import outlines
    outs = outlines.char_outlines(page.parent, page)
    done, hl, vl = set(), [], []
    for g in glyphs:
        # (the character's own outline: another glyph may share its origin, a notehead its stem piece's)
        name = g.font.split('+')[-1]
        o = next((o for dx in (-0.1, 0, 0.1) for dy in (-0.1, 0, 0.1)
                  for c, o in outs.get((name, round(g.x + dx, 1), round(g.y + dy, 1)), [])
                  if (fnt.decode(c, g.font) if fnt.decode else c) == g.c), None)
        bars = bar_contours(o.ops) if o is not None and o.bbox else None
        if not bars:
            continue
        done.add(id(g))
        for x0, y0, x1, y1 in bars:
            if x1 - x0 > y1 - y0:
                hl.append((x0, x1, (y0 + y1) / 2, y1 - y0))
            else:
                vl.append(((x0 + x1) / 2, y0, y1, x1 - x0))
    return done, hl, vl


def merge_collinear(lines):
    """Lines (a0, a1, c, width) drawn in pieces end to end (glyphs: Encore's staff segments, stacked stem pieces,
    barline pieces down a system): pieces on one line (c within 0.05 pt), of one width (within 0.05 pt), touching or
    overlapping (within 0.1 pt) are one line."""
    out = []
    for l in sorted(lines, key=lambda l: (round(l[2], 1), l[0])):
        m = out[-1] if out else None
        if m and abs(m[2] - l[2]) < 0.05 and abs(m[3] - l[3]) < 0.05 and l[0] <= m[1] + 0.1:
            out[-1] = (m[0], max(m[1], l[1]), m[2], m[3])
        else:
            out.append(l)
    return out


def merge_hairlines(lines):
    """Lines (a0, a1, c, width) with bundles of hairlines merged: a PostScript driver (Finale 2002 through
    PScript5 and Distiller) draws each thick line as parallel hairlines one device pixel apart (0.06 pt),
    possibly split over several paths. A bundle (same extent, each line touching the next) becomes one
    line at its centre, as wide as the bundle."""
    by_ext = collections.defaultdict(list)
    out = []
    for l in lines:
        (by_ext[(round(l[0], 1), round(l[1], 1))] if l[3] < 0.1 else out).append(l)
    for ext, ls in by_ext.items():
        ls.sort(key=lambda l: l[2])
        run = [ls[0]]
        for l in ls[1:] + [None]:
            if l is not None and l[2] - run[-1][2] <= 1.5 * max(l[3], run[-1][3]) + 1e-3:
                run.append(l)
                continue
            if len(run) == 1:
                out.append(run[0])
            else:
                lo, hi = run[0][2], run[-1][2]
                out.append((min(r[0] for r in run), max(r[1] for r in run), (lo + hi) / 2, hi - lo + run[0][3]))
            run = [l]
    return out


def music_fonts(glyphs, fnt):
    """The fonts of a page's glyphs that are music fonts: the main one (`music_font`), the profile's `extra_fonts`,
    with `music_fonts_by_heads` every font with that many noteheads, and the font of symbols set as text."""
    # (font names compared without a subset prefix, 'ABCDEF+OpusSpecialStd')
    out = {music_font(glyphs, fnt)} | {g.font for g in glyphs if g.font.split('+')[-1] in fnt.extra_fonts}
    if fnt.music_fonts_by_heads:
        # every font with noteheads is a music font (Capella: one subset font per staff size)
        heads = collections.Counter(g.font for g in glyphs if g.c in fnt.NOTEHEADS)
        out |= {f for f, n in heads.items() if n >= fnt.music_fonts_by_heads}
    # a font holding nothing but staff symbols of the profile in Unicode's private use area (SMuFL): a music font too
    # (MuseScore 3.6 sets its breath marks in Bravura, the rest in Leland, and its dynamics in LelandText, with the
    # metronome notes: those are made texts again by `read_page`); a text font never draws from that area, and
    # LelandText's metronome notes otherwise come with their '=' and number
    from .fonts import tables  # (here: the font modules import this one)
    staff_chars = tables.known(fnt, tables.STAFF_ROLES) | set(fnt.MET_NOTES)
    by_font = collections.defaultdict(set)
    for g in glyphs:
        by_font[g.font].add(g.c)
    out |= {f for f, cs in by_font.items()
            if all(len(c) == 1 and 0xE000 <= ord(c) <= 0xF8FF and c in staff_chars for c in cs)}
    out.add(fnt.TEXT_SYMBOL_FONT)
    return out


def music_font(glyphs, fnt):
    """The font holding the noteheads/clefs. Some fonts' clefs are plain letters (Capella: 'A', 'E'), so
    without any notehead a font holding clefs is the music font only if most of its glyphs are music
    symbols of the profile: not a text font with an 'A' in the title (e.g. a music font re-encoded by
    the PDF printer, whose own glyphs aren't recognised)."""
    cnt = collections.Counter(g.font for g in glyphs if g.c in fnt.NOTEHEADS or g.c in fnt.CLEFS)
    if fnt.LINE_GLYPHS:
        # (the font drawing the staves: a page of few notes and much text, whose letters include 'w' and '?', the
        # whole note and the bass clef of the Sonata layout, had made the lyrics' font the music font)
        lines = collections.Counter(g.font for g in glyphs if g.c and g.c in fnt.LINE_GLYPHS)
        if lines:
            return lines.most_common(1)[0][0]
    if not cnt:
        return None
    if not any(g.c in fnt.NOTEHEADS for g in glyphs):
        from .fonts import tables
        known = tables.known(fnt, ('rest', 'clef', 'accidental', 'flag', 'time_digit', 'dot', 'clef8'))
        total = collections.Counter(g.font for g in glyphs if g.c.strip())
        ours = collections.Counter(g.font for g in glyphs if g.c in known)
        cnt = collections.Counter({f: n for f, n in cnt.items() if ours[f] > total[f] / 2})
        if not cnt:
            return None
    return cnt.most_common(1)[0][0]


def find_staves(hl, vl=()):
    """Staves = 5 equally spaced horizontal lines with the same extent. MuseScore draws staff lines
    in one segment per measure; collinear touching segments are merged first. With the page's vertical
    lines `vl`, also one-line staves (percussion, `one_line_staves`)."""
    rows = collections.defaultdict(list)
    for x0, x1, y, w in hl:
        if x1 - x0 < 5:
            continue  # not a staff line piece (e.g. the end of a bracket touching the top line)
        rows[round(y, 1)].append((x0, x1, y, w))
    lines = []
    for segs in rows.values():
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
                staves.append(MStaff(lines[run[-1]][2], x0, x1, (lines[run[-1]][2] - lines[run[0]][2]) / 4))
                break
    if vl:
        staves += one_line_staves([l for i, l in enumerate(lines) if i not in used], staves, vl)
    staves.sort(key=lambda s: s.yb)
    return staves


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
        out.append(MStaff(y + 2 * sp, x0, x1, sp, lines=1))
    return out


VOLTA_NUMBER = re.compile(r'^\s*\d+\s*\.?(?:\s*[,.]\s*\d+\s*\.?)*\s*$')


KEPT_TEXTS = ('used', 'lyric', 'label', 'header', 'tempo', 'tempo-part', 'volta', 'figure')


def kept_extent(staves, mus, texts, sp, P=None):
    """Box (x0, y0, x1, y1) of what the reading of a page keeps, for the page margins (`common.page_layout`):
    the staves' lines, the music glyphs (their x extent; a glyph's box may be line-height tall, so a space around
    its origin vertically), the texts of kinds that are written (`KEPT_TEXTS`; not page numbers, their span's box
    to its baseline) and, from the page's drawing `P`, arcs (ties, slurs, braces) and the vertical lines at the
    staves (barlines, stems, a system's bracket). Left out: printer's marks, footers, measure numbers, images."""
    boxes = [(st.x0, st.bar0, st.x1, st.bar1) for st in staves]
    boxes += [(g.bbox[0], g.y - sp, g.bbox[2], g.y + sp) for g in mus]
    boxes += [(t['x0'], t.get('top', t['y'] - t['size']), t['x1'], t['y']) for t in texts if t['kind'] in KEPT_TEXTS
              and not (t['kind'] == 'header' and t['text'].strip().isdigit())]
    if P is not None:
        boxes += [tuple(a.rect) for a in P['arcs']]
        boxes += [(x - w / 2, y0, x + w / 2, y1) for x, y0, y1, w in P['vl']
                  if any(st.x0 - 3 * st.sp <= x <= st.x1 + st.sp and y0 < st.bar1 and y1 > st.bar0 for st in staves)]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def read_voltas(system, P, texts, sp):
    """Volta (first/second ending) brackets over a system: a horizontal line above its top staff with a
    hook down at its start, the number ("1.", "1, 2.") inside after the hook, and a hook at its end when
    the ending is closed. A bracket starting at the system's start without a number continues the
    previous system's. Returns [(x0, x1, numbers or None, closed)]; the numbers' texts are used up."""
    top = system[0]
    out = []
    for x0, x1, y, w in P['hl']:
        if not (top.top - 7 * sp < y < top.top - 0.8 * sp and x1 - x0 > 3 * sp
                and top.x0 - sp <= x0 and x1 <= top.x1 + sp):
            continue

        def hook(x):
            return any(abs(vx - x) < 0.6 and abs(vy0 - y) < 0.6 and sp < vy1 - vy0 < 5 * sp
                       for vx, vy0, vy1, vw in P['vl'])
        if not hook(x0):
            continue
        num = [t for t in texts if t['kind'] is None and VOLTA_NUMBER.match(t['text'])
               and x0 - 0.5 <= t['x0'] < x0 + 3 * sp and y < t['y'] < y + 4 * sp]
        if num:
            num[0]['kind'] = 'volta'
            numbers = tuple(int(n) for n in re.findall(r'\d+', num[0]['text']))
        elif x0 < top.x0 + 6 * sp:
            numbers = None  # continued from the previous system
        else:
            continue
        out.append((x0, x1, numbers, hook(x1)))
    return sorted(out, key=lambda v: v[:2])  # (numbers may be None: not comparable)


def split_incipits(staves):
    """(staves, incipits): an incipit is a short staff left of the first system's staves, at the same
    height as one of them, within a staff space (the original clefs and notes of an early-music edition;
    LilyPond sets them up to ~0.6 sp off)."""
    incipits = [s_ for s_ in staves if any(o is not s_ and abs(o.yb - s_.yb) < s_.sp and o.x0 > s_.x1
                                            for o in staves)]
    return [s_ for s_ in staves if s_ not in incipits], incipits


def brace_span(g, fnt):
    """Vertical extent of a brace/bracket glyph."""
    if fnt.BRACE_HEIGHT:
        return g.y - fnt.BRACE_HEIGHT * g.size, g.y
    return g.bbox[1], g.bbox[3]


def group_systems(staves, vl, mus, fnt):
    """Consecutive staves with the same horizontal extent form a system when a vertical line or a
    bracket/brace glyph at their left edge joins them."""
    systems = []
    for st in staves:
        if systems:
            prev = systems[-1][-1]
            same = abs(prev.x0 - st.x0) < 1 and abs(prev.x1 - st.x1) < 1
            joined = any(abs(x - st.x0) < 3 * st.sp and y0 <= prev.yb + 0.5 and y1 >= st.top - 0.5 for x, y0, y1, w in vl) \
                or any(g.c in fnt.BRACE_GLYPHS and g.x < st.x0 and brace_span(g, fnt)[0] <= prev.yb
                       and brace_span(g, fnt)[1] >= st.top for g in mus)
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


def parse_page(page, pageno, log, habits=None, *, fnt):
    """Parse one page. Returns (systems, group, info) where each system is a list of per-staff dicts
    (see common.build) and info has the staff labels. `habits`: the conventions measured on the score's
    earlier pages ({name: setting}), used on a page that shows no evidence of its own; updated."""
    habits = {} if habits is None else habits
    P = read_page(page, fnt)
    mus, texts, hl, vl, beams, arcs = P['mus'], P['texts'], P['hl'], P['vl'], P['beams'], P['arcs']
    staves = find_staves(hl, vl)
    if not staves:
        return [], None, {}
    staves, incipits = split_incipits(staves)
    if incipits:
        # what is drawn on an incipit (original clefs and first notes) is not part of the music
        def on_incipit(x, y):
            return any(s_.x0 - 0.5 * s_.sp <= x <= s_.x1 + 0.5 * s_.sp and s_.top - 4 * s_.sp <= y <= s_.yb + 4 * s_.sp
                       for s_ in incipits)
        mus[:] = [g for g in mus if not on_incipit(g.x, g.y)]
        texts[:] = [t for t in texts if not on_incipit(t['x0'], t['y'])]
    # notes drawn as one glyph (head and stem): read as their notehead, the stem added with the page's stems (below);
    # a character another staff role also claims is that (a family extending another may give it another meaning)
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
    systems = group_systems(staves, vl, mus, fnt)
    sp = sorted(s.sp for s in staves)[len(staves) // 2]
    u = sp / 4  # scale for tolerances in common (fitted to a 4pt staff space)
    hairpins = read_hairpins(page, u)

    @functools.lru_cache(maxsize=None)
    def staff_of(y):
        return min(staves, key=lambda s: (s.dist(y), abs(s.center - y)))

    # glyph sizes: the normal size is the most common notehead size (smaller ones: grace/cue notes); with staves of
    # several sizes, the most common size per staff space, times each staff's own (`staff_hsize`)
    hsize = collections.Counter(round(g.size, 1) for g in mus if g.c in fnt.NOTEHEADS).most_common(1)
    hsize = hsize[0][0] if hsize else None
    mixed_sizes = any(abs(s_.sp - sp) > 0.02 * sp for s_ in staves)
    hrel = collections.Counter(round(g.size / staff_of(g.y).sp, 2) for g in mus if g.c in fnt.NOTEHEADS).most_common(1)

    def staff_hsize(ssp):
        return round(hrel[0][0] * ssp, 1) if mixed_sizes and hrel else hsize

    def head_staff(g):
        """Staff of a notehead: the nearest one, unless the head lies outside it and the ledger lines it
        would need there are missing while the other neighbouring staff needs none (or has them)."""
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

    # a breath-mark glyph beside a tuplet number is part of its marking (Encore draws a ',' by each of its numbers)
    tup = [g for g in mus if g.c in fnt.TUPLET_DIGITS]
    if tup:
        mus = [g for g in mus if not (fnt.ARTIC.get(g.c) == 'breath' and any(
            abs(t.x - g.x) < 3.75 * sp and abs(t.y - g.y) < 6.25 * sp for t in tup))]
    by_staff = collections.defaultdict(list)
    staff_by_head = {id(g): head_staff(g) for g in mus if g.c in fnt.NOTEHEADS}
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

    # line widths scale with their staff (a smaller staff's stems and barlines are thinner: MuseScore's small
    # staves): on a page with staves of several sizes, each vertical line's width is taken at the page's size,
    # scaled by the staff it covers most (or the nearest), so that stems and barlines are told apart on every staff
    if mixed_sizes:
        def scaled(v):
            st_ = max(staves, key=lambda s_: min(v[2], s_.yb) - max(v[1], s_.top))
            return (v[0], v[1], v[2], v[3] * sp / st_.sp)
        vl = [scaled(v) for v in vl]
    # stems (thin vertical lines) and barlines (thicker ones spanning a whole staff)
    stem_w = collections.Counter(round(w, 2) for x, y0, y1, w in vl if y1 - y0 < 4.5 * sp).most_common(1)
    stem_w = stem_w[0][0] if stem_w else 0.1 * sp
    verticals = fnt.verticals or measured_verticals(vl, staves, sp, mus, fnt, stem_w, habits)
    if verticals:
        stems, barls = verticals(vl, staves, sp, mus, fnt)
    else:
        stems = [v for v in vl if v[3] <= stem_w + 0.05 and v[2] - v[1] > 1.5 * sp]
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
    # multi-measure rests (H-bars): before the barlines are used, their end strokes leave them
    mmrests = multi_rests(staves, hl, barls, beams, mus, texts, sp, fnt)
    if mmrests:
        ends = {id(v) for r in mmrests.values() for m in r for v in m['ends']}
        barls = [v for v in barls if id(v) not in ends]
        stems = [v for v in stems if id(v) not in ends]
        gone = {id(g) for r in mmrests.values() for m in r for g in m['digits']}
        for k in by_staff:
            by_staff[k] = [g for g in by_staff[k] if id(g) not in gone]
        bars_ = {id(m['beam']) for r in mmrests.values() for m in r if m['beam'] is not None}
        beams = [b for b in beams if id(b) not in bars_]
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
    for g, way in drawn_stems:
        # (the engraver's stem: 3.5 spaces from the head's centre, at its right edge going up, its left edge going down)
        gsp = staff_of(g.y).sp
        if way == 'up':
            stems.append((g.bbox[2] - stem_w / 2, g.y - 3.5 * gsp, g.y, stem_w))
        else:
            stems.append((g.x + stem_w / 2, g.y, g.y + 3.5 * gsp, stem_w))

    # ---- text: labels, header/footer, lyrics, expressions ----
    for t in texts:
        t['kind'] = None
    top_staff, bottom_staff = staves[0], staves[-1]

    def header_aligned(t):
        return abs((t['x0'] + t['x1']) / 2 - P['width'] / 2) < 0.05 * P['width'] \
            or t['x1'] > top_staff.x1 - 2 * sp or t['x1'] < top_staff.x0

    def over_music(t):
        # a tempo text set high above the first staff ("Joyfully" over a metronome mark): it starts after
        # the staff's beginning and is not laid out like a header line
        return t['y'] > top_staff.top - 12 * sp and t['x0'] > top_staff.x0 + 2 * sp and not header_aligned(t)
    for t in texts:
        near_st = min(staves, key=lambda s: abs(s.center - t['y']))
        sys_number = t['text'].strip().isdigit() and t['y'] < near_st.top \
            and any(sys_[0] is near_st for sys_ in systems)  # (a measure number, below)
        if t['x1'] < near_st.x0 + 0.5 and near_st.top - 2 * sp <= t['y'] <= near_st.yb + 3 * sp and not sys_number:
            t['kind'] = 'label'
            t['label_staff'] = near_st
        elif (t['y'] < top_staff.top - 6 * sp and not over_music(t)) \
                or (t['y'] < top_staff.top - 2.5 * sp and header_aligned(t)):
            # the header: well above the first staff, or a little above it but laid out like a header line
            # (centred on the page, flush right, or left of the staves), unlike a tempo mark over the music
            t['kind'] = 'header'
        elif t['text'].strip().isdigit() and t['flags'] & 2:
            # italic digits: measure number at the start of a system, else a tuplet number
            t['kind'] = 'measure-number' if t['x0'] < near_st.x0 + 2 * sp or not fnt.text_tuplets else 'tuplet'
        elif t['text'].strip().isdigit() and t['x0'] < near_st.x0 + 2 * sp and t['y'] < near_st.top \
                and any(sys_[0] is near_st for sys_ in systems):
            # upright digits at the start of a system, above its top staff: a measure number (LilyPond)
            t['kind'] = 'measure-number'
        elif t['text'].strip().isdigit() and t['x0'] < near_st.x0 + 2 * sp and 0 < t['y'] - near_st.bar1 < 6 * sp \
                and any(sys_[-1] is near_st for sys_ in systems):
            # or below its last staff (Finale): before the clef ends, where no lyric or figure starts
            t['kind'] = 'measure-number'
    # the end of a metronome mark's line, in another style ("q = 40 - stets" then a bold italic "pp"), is no header
    # line by itself, wherever it stands on the page (a running header may be set in several styles too)
    for t in sorted(texts, key=lambda t: t['x0']):
        if t['kind'] == 'header' and any(
                o['kind'] is None and over_music(o) and o['y'] < top_staff.top and abs(o['y'] - t['y']) < 0.5
                and o['font'] != t['font'] and '=' in o['text']
                and abs(t['x0'] - o['x1']) < 0.5 * t['size'] for o in texts):
            t['kind'] = None
    # figured bass (before lyrics and expressions: its digits are neither). LilyPond sets the figures' digits in
    # its music font, as time digits of a smaller size under the staff (a time signature stands inside it): each
    # a text of its own here, sized as drawn (a time digit is 2 spaces tall, half its em); figures, or put back
    mdigits = music_figure_digits(by_staff, systems, sp, fnt)
    texts.extend(mdigits)
    figures = figured_bass(texts, by_staff, P.get('strokes', ()), systems, sp, hsize, fnt, habits)
    if mdigits:
        taken = {id(t['glyph']) for t in mdigits if t['kind'] == 'figure'}
        for k in by_staff:
            by_staff[k] = [g for g in by_staff[k] if id(g) not in taken]
        texts[:] = [t for t in texts if 'glyph' not in t]
    # a line right under a header line, aligned with it, continues it ("(1833-97)" under the composer)
    for t in sorted(texts, key=lambda t: t['y']):
        if t['kind'] is None and t['y'] < top_staff.top and any(
                h['kind'] == 'header' and 0 < t['y'] - h['y'] <= 1.5 * h['size']
                and min(abs(t['x0'] - h['x0']), abs(t['x1'] - h['x1']),
                        abs(t['x0'] + t['x1'] - h['x0'] - h['x1']) / 2) < sp for h in texts):
            t['kind'] = 'header'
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
    if lyr_style is not None and lyr_style != habits.get('lyric_style'):
        # lyrics give most notes of their staff a syllable; texts below the staves of an instrumental score
        # (cresc., con sord.) are a few per system. A style is the score's lyrics once a page shows it dense
        # enough (remembered: a later page may have few syllables, e.g. a short ending); never dense, it is
        # text (expressions)
        words = [t for t in cand if (t['font'], t['size']) == lyr_style]
        under = {id(st) for t in words for sys_ in systems for st in sys_ if band[id(st)][0] < t['y'] < band[id(st)][1]}
        heads = sum(1 for g in mus if g.c in fnt.NOTEHEADS and id(staff_of(g.y)) in under)
        nwords = sum(len(t['text'].split()) for t in words)
        habits.setdefault('lyric_density', []).append((pageno, round(nwords / max(heads, 1), 2)))
        if nwords >= 0.25 * heads:
            habits['lyric_style'] = lyr_style
        else:
            # (a page where expressions outnumber the syllables: the score's lyric style, if confirmed; not
            # confirmed yet, `convert` reads the page again if a later page confirms this style)
            if 'lyric_style' not in habits:
                habits.setdefault('lyric_sparse', {})[pageno] = lyr_style
            lyr_style = habits.get('lyric_style')
    for t in cand:
        if (t['font'], t['size']) == lyr_style and not any(
                b.x0 - 1 <= t['x0'] and t['x1'] <= b.x1 + 1 and b.y0 <= t['y'] <= b.y1 + 1 for b in P['boxes']):
            t['kind'] = 'lyric'
            t['staff'] = next(st for sys_ in systems for st in sys_ if band[id(st)][0] < t['y'] < band[id(st)][1])
    if lyr_style is not None:
        # syllables set in another font of the lyrics' size (an editor's italic text underlay, "die Kro-ne"): lyrics
        # where they stand on a lyric row, the baseline of a syllable of their staff (a few words in a line) or a
        # height below a staff where the score has lyrics (a whole line)
        def lyric_row_heights():
            hs = set(habits.get('lyric_heights', ()))
            for st_ in {id(t['staff']): t['staff'] for t in texts if t['kind'] == 'lyric'}.values():
                ys = [t['y'] for t in texts if t['kind'] == 'lyric' and t['staff'] is st_]
                hs.add(round((min(ys) - st_.yb) / st_.sp, 1))
            return hs
        # (and, like the lyric style, only as a row dense enough for lyrics: "(cresc.)" or "Tutti" beside a stray
        # syllable is an expression)
        row_hs = lyric_row_heights()
        rows_ = collections.defaultdict(list)
        for t in cand:
            if t['kind'] is not None or t['size'] != lyr_style[1] or any(
                    b.x0 - 1 <= t['x0'] and t['x1'] <= b.x1 + 1 and b.y0 <= t['y'] <= b.y1 + 1 for b in P['boxes']):
                continue
            st_ = next(st for sys_ in systems for st in sys_ if band[id(st)][0] < t['y'] < band[id(st)][1])
            mates = [u_ for u_ in texts if u_['kind'] == 'lyric' and u_['staff'] is st_ and abs(u_['y'] - t['y']) < 0.5]
            if mates or any(abs((t['y'] - st_.yb) / st_.sp - h) < 0.3 for h in row_hs):
                rows_[id(st_), round(t['y'])].append((t, st_, mates))
        for row in rows_.values():
            st_ = row[0][1]
            mates = {id(u_): u_ for _, _, ms in row for u_ in ms}.values()
            nwords = sum(len(u_['text'].split()) for u_ in [t for t, _, _ in row] + list(mates))
            heads = sum(1 for g in mus if g.c in fnt.NOTEHEADS and staff_of(g.y) is st_)
            if nwords >= max(2, 0.25 * heads):
                for t, _, _ in row:
                    t['kind'], t['staff'] = 'lyric', st_
    # under a staff, the lyric rows run on at most 1.8 text sizes apart (verses). A row of the lyrics' style after
    # a wider gap is lyrics only where the score has lyrics at that height below a staff (another staff of the
    # page, an earlier page: `habits['lyric_heights']`, in staff spaces); else a text over the next staff
    # ("sifflé"). Under the page's bottom staff, it is the footer ("This edition (c) ...").
    lyr_staves = {id(t['staff']): t['staff'] for t in texts if t['kind'] == 'lyric'}.values()
    blocks, heights = {}, set(habits.get('lyric_heights', ()))
    for st_ in lyr_staves:
        rows_ = sorted({round(t['y'], 1) for t in texts if t['kind'] == 'lyric' and t['staff'] is st_})
        cut = next((b_ for a_, b_ in zip(rows_, rows_[1:]) if b_ - a_ > 1.8 * lyr_style[1]), None)
        blocks[id(st_)] = cut
        heights |= {round((y - st_.yb) / st_.sp, 1) for y in rows_ if cut is None or y < cut - 0.5}
    for st_ in lyr_staves:
        cut = blocks[id(st_)]
        if cut is None:
            continue
        for t in texts:
            if t['kind'] == 'lyric' and t['staff'] is st_ and t['y'] >= cut - 0.5 and (
                    st_ is bottom_staff or not any(abs((t['y'] - st_.yb) / st_.sp - h) < 0.75 for h in heights)):
                t['kind'] = None
                del t['staff']
    habits['lyric_heights'] = sorted(heights)
    lfnt = lyric_convention(texts, hl, sp, fnt, habits)
    dyn_anchor(systems, mus, texts, sp, fnt, habits)
    # footer: text below the last staff and its lyrics
    # (the music reaches down to its lowest lyrics, dashed lines and dynamics: a text level with them is
    # part of it, e.g. "cresc. - - -" under the last staff)
    low = max([bottom_staff.yb] + [t['y'] for t in texts if t['kind'] == 'lyric']
              + [d[2] + 0.5 * sp for d in P['dashed'] if d[2] > bottom_staff.yb]
              + [g.y + 0.5 * sp for g in mus if g.c in fnt.DYN and g.y > bottom_staff.yb])
    for t in texts:
        if t['kind'] is None and t['y'] > low + 2 * sp and t['y'] > bottom_staff.yb + 5 * sp:
            t['kind'] = 'footer'
    # metronome marks: note glyph (in the text music font) followed by "= N", or a metric modulation:
    # two notes and no number ("(h = h.)"). The run of texts on the line from the first note is read
    # as one mark: notes (a dot right after one, in its text or as a "." of its own), "=", the number.
    def met_note(t):
        # (a metronome note that is a letter, Maestro's 'q', is one in the music font, in MET_FONTS, or as a word of its
        # own in a text with an '=' ("q = 66" in a text font): otherwise a letter, "Aquela que...")
        txt = t['text']
        if fnt.MET_FONTS:
            return t['font'].split('+')[-1] in fnt.MET_FONTS and any(c in fnt.MET_NOTES for c in txt)

        def alone(k):
            return not (k > 0 and txt[k - 1].isalpha()) and not (k + 1 < len(txt) and txt[k + 1].isalpha())
        return any(c in fnt.MET_NOTES and (t.get('music') or not c.isascii() or not c.isalpha()
                                           or ('=' in txt and alone(k))) for k, c in enumerate(txt))
    for t in sorted(texts, key=lambda t: (round(t['y']), t['x0'])):
        if t['kind'] is not None or not met_note(t):
            continue
        t['kind'] = 'tempo'
        run, last = [t], t
        while True:
            nxt = [u_ for u_ in texts if u_['kind'] is None and abs(u_['y'] - t['y']) < 2
                   and -sp <= u_['x0'] - last['x1'] < 3 * sp]
            if not nxt:
                break
            last_, last = last, min(nxt, key=lambda u_: u_['x0'])
            if re.search(r'\d\s*$', last_['text']) and re.match(r'\s*[^\W\d_]{2}', last['text']) and not met_note(last):
                break  # (the mark ends with its number: "q = 96 rit. - - -", a text of its own)
            last['kind'] = 'tempo-part'
            run.append(last)
        notes, num = [], None  # notes: [beat type, dots]
        for u_ in run:
            txt = u_['text']
            for k, c in enumerate(txt):
                if c in fnt.MET_NOTES and (u_ is t or met_note(u_)):
                    notes.append([fnt.MET_NOTES[c], 0])
                elif notes and ((c == fnt.MET_DOT and (u_.get('music') or not c.isalnum()))
                                or (c == '.' and not txt[:k].strip('.'))):
                    notes[-1][1] += 1  # a dot after a note ("h." or "h" then ".")
            # ("= ca. 100": an approximate tempo)
            m = re.search(r'=\s*(?:(?:ca|c|circa|approx)\.?\s*)?(\d+(?:\.\d+)?)', txt)
            if m:
                num = float(m.group(1))
                num = int(num) if num == int(num) else num
        if num is None and notes and not any('=' in u_['text'] for u_ in run):
            # a note glyph drawing its own '=' (Capella's): the number right after it
            for u_ in run[1:]:
                m = re.match(r'\s*\(?\s*(\d+(?:\.\d+)?)', u_['text'])
                if m:
                    num = float(m.group(1))
                    num = int(num) if num == int(num) else num
                    break
        before = [u_ for u_ in texts if u_ is not t and u_['kind'] is None and abs(u_['y'] - t['y']) < 2
                  and -sp <= t['x0'] - u_['x1'] < 3 * sp]
        label = " ".join(b['text'].strip() for b in before).strip()
        for b in before:
            b['kind'] = 'tempo-part'
        x0 = min([t['x0']] + [b['x0'] for b in before])
        label = label.rstrip('(').strip()
        if not label:
            # a tempo text set on the line just above the metronome mark, starting near it, is its label
            above = [u_ for u_ in texts if u_['kind'] is None and 0 < t['y'] - u_['y'] < 2 * u_['size']
                     and abs(u_['x0'] - x0) < 3 * sp]
            if above:
                u_ = max(above, key=lambda u_: u_['y'])
                u_['kind'] = 'tempo-part'
                label = u_['text'].strip()
        if num is None and len(notes) >= 2:
            t['tempo'] = (x0, label, tuple(notes[0]) + (None,) + tuple(notes[1]))  # metric modulation
        else:
            # (with a number, the note just before it: "q = q: q = 100" is read as q = 100)
            t['tempo'] = (x0, label, tuple(notes[-1 if num is not None else 0]) + (num,))
    for t in texts:
        if t['kind'] is None:
            t['boxed'] = any(b.x0 - 1 <= t['x0'] and t['x1'] <= b.x1 + 1 and b.y0 - 1 <= t['y'] <= b.y1 + 1
                             and b.width < 6 * sp for b in P['boxes'])
    # a staff's name printed above it at the system's start (Finale's percussion staves, "Tenor" over a staff
    # entering mid-score): bold upright words starting at the staff's start, before its first note or rest, within
    # 4.5 sp above it, for a staff without a label at its left (lyrics are not bold). Not a text printed again at
    # its x over another staff (a tempo mark repeated over a staff group, Sibelius's "Ruhig")
    left_named = {id(t['label_staff']) for t in texts if t['kind'] == 'label'}
    first_event = {}
    for g in mus:
        if g.c in fnt.NOTEHEADS or g.c in fnt.RESTS:
            s_ = staff_of(g.y)
            if s_.dist(g.y) < 2 * s_.sp and g.x > s_.x0:
                first_event[id(s_)] = min(first_event.get(id(s_), g.x), g.x)
    for t in texts:
        if t['kind'] is not None or not re.search(r'[^\W\d_]', t['text']) or not t.get('flags', 0) & 16 \
                or t.get('flags', 0) & 2:
            continue
        below = [s_ for s_ in staves if 0 < s_.bar0 - t['y'] <= 4.5 * s_.sp]
        if not below:
            continue
        s_ = min(below, key=lambda s_: s_.bar0 - t['y'])
        if any(u is not t and u['text'].strip() == t['text'].strip() and abs(u['x0'] - t['x0']) < 3 * s_.sp
               and abs(u['y'] - t['y']) > 2 * s_.sp for u in texts):
            continue
        if id(s_) not in left_named and s_.x0 - 0.5 * s_.sp <= t['x0'] \
                and t['x0'] < first_event.get(id(s_), s_.x0):
            t['kind'] = 'label'
            t['label_staff'] = s_
    labels = {}
    for t in texts:
        if t['kind'] == 'label':
            labels.setdefault(id(t['label_staff']), []).append(t)

    def read_system(si, system, fnt, lfnt, texts, labels, dashed, groups, log):
        """The per-staff dicts of one system read with the profile `fnt` (`lfnt` for its lyrics). The page's
        state it changes is passed in (text kinds and staves, staff labels, dashed lines, staff groups), so
        that a system can be read again with another profile on copies of it."""
        where = f"p{pageno} s{si + 1}"
        def dyn_staff(y):
            """The staff a dynamic at height y belongs to: in a gap between two staves, the upper one if its kind
            of staff takes dynamics below it and the lower one's doesn't take them above (and the reverse), as
            learned by `dyn_anchor`; else the nearest, the staff above counting `dyn_above_bias` sp nearer (the
            profile's prior)."""
            up = [s_ for s_ in system if s_.yb < y]
            dn = [s_ for s_ in system if s_.top > y]
            # (a dynamic whose origin is inside a staff is that staff's: Encore's stand on its top line)
            inside = [s_ for s_ in system if s_.top <= y <= s_.yb]
            if inside:
                return inside[0]
            if up and dn:
                upper, lower = max(up, key=lambda s_: s_.yb), min(dn, key=lambda s_: s_.top)
                ly = habits.get('lyric_staves', ())
                su = dyn_side(habits, 'lyric' if id(upper) in ly else 'plain')
                sl = dyn_side(habits, 'lyric' if id(lower) in ly else 'plain')
                if su == 'below' and sl != 'above':
                    return upper
                if sl == 'above' and su != 'below':
                    return lower
            return min(system, key=lambda s_: s_.dist(y) - (fnt.dyn_above_bias * s_.sp if s_.yb < y else 0))

        def through_(cover):
            # barlines drawn through the gaps between the group's staves
            return all(any(b[1] <= system[i].yb + 0.5 and b[2] >= system[i + 1].top - 0.5 for b in barls)
                       for i in cover[:-1])
        # brackets over some of the staves (MuseScore: thick vertical lines just left of the system, from the
        # top line of the group's first staff to the bottom line of its last one, wherever it starts); over twice the
        # width of the stems (stem_w may be the barlines' width: MuseScore 3.6 draws a vocal score's barlines staff by
        # staff, as short as stems and more of them on a page; its bracket is 2.4 times as wide as they are)
        thick_brackets = []
        for x, y0, y1, w in vl:
            if w > 2 * stem_w and system[0].x0 - 3 * sp < x < system[0].x0 and y0 < system[-1].yb and y1 > system[0].top:
                cover = [i for i, s_ in enumerate(system) if s_.top >= y0 - sp and s_.yb <= y1 + sp]
                if cover:
                    thick_brackets.append(dict(symbol='bracket', staves=cover, barthrough=through_(cover)))
        groups += thick_brackets
        # square brackets (sub-groups) drawn as separate lines: a thin vertical line just left of the system,
        # each end touching a short horizontal hook pointing to the staves
        hooks_ = [(a, b, y) for a, b, y, w in hl if b - a < 1.5 * sp]
        for x, y0, y1, w in vl:
            if w <= stem_w + 0.05 and system[0].x0 - 4 * sp < x < system[0].x0 - 0.5 and all(
                    any(abs(y - ye) < 0.5 and abs(a - x) < 0.5 and b > x for a, b, y in hooks_) for ye in (y0, y1)):
                cover = [i for i, s_ in enumerate(system) if s_.top >= y0 - sp and s_.yb <= y1 + sp]
                if cover:
                    thick_brackets.append(dict(symbol='square', staves=cover, barthrough=through_(cover)))
        sysdata = []
        mensur = []  # (x, staff) of the barlines between the staves (Mensurstriche)
        sys_barls = barls + tick_barlines(system, barls, sp, stems + P['vdashed'], mensur)
        sys_barls += missing_barlines(system, sys_barls, sp)
        for pi, st in enumerate(system):
            gs = sorted(by_staff[id(st)], key=lambda g: g.x)
            # a staff of another size (e.g. a smaller one) is read with its own staff space
            ssp = st.sp if abs(st.sp - sp) > 0.02 * sp else sp
            sdata = parse_staff(st, gs, stems, sys_barls, beams, ssp, staff_hsize(st.sp), where, log, fnt,
                                align_sp=max(s_.sp for s_ in system) if mixed_sizes else None)
            sdata.update(page=pageno, sysno=si + 1, staff=st, glyphs=gs,
                         mensur=[x for x, s_ in mensur if s_ is st])
            # an acciaccatura: a short slanted stroke across a grace chord's stem (MuseScore 4)
            for ch in sdata['chords']:
                for gch in ch[0].graces:
                    s_ = gch[0].stem
                    if s_ and any(min(x0, x1) < s_[0] < max(x0, x1) and min(s_[1], gch[0].y) - 0.5 * ssp
                                  <= (y0 + y1) / 2 <= max(s_[1], gch[0].y) + 0.5 * ssp
                                  for x0, y0, x1, y1 in P.get('strokes', ())):
                        gch[0].slash = True
            for m in mmrests.get(id(st), ()):
                # (a measure rest: it lasts its measure, `multi` measures in all)
                sdata['rests'].append(dict(x=(m['x0'] + m['x1']) / 2, y=st.center, dur=F(4), glyph='multirest',
                                           w=m['x1'] - m['x0'], multi=m['n']))
            if figures.get(id(st)):
                attach_figures(sdata, figures[id(st)], ssp)
            sysdata.append(sdata)
        guests = cross_staff_beams(system, sysdata, sp)
        for st, sdata in zip(system, sysdata):
            # (voices are told apart geometrically: rests off their place, stems both ways at one x)
            (fnt.voices or layer_voices)(st, sdata, st.sp if abs(st.sp - sp) > 0.02 * sp else sp, log, where)
        for host, ch, group in guests:
            # (a chord of the beam printed on the neighbouring staff: in the beam's voice, on the beam's staff)
            for h in ch:
                h.voice = common.voice_of('c', group[0])
            sysdata[host]['chords'] = sorted(sysdata[host]['chords'] + [ch], key=lambda c: c[0].x)
        # braces (filled curves left of the system covering several staves): the staves are one part,
        # named by the text beside the brace
        # brackets drawn as narrow filled shapes left of the staves (Finale), square brackets as 3-line
        # paths: staff groups of this system (indices in the system), barlines through when barlines
        # cross the gaps between their staves
        sysgroups = []
        shapes = left_shapes(arcs, system, sp)
        for sym, rects in (('bracket', [r for r, brace in shapes if not brace]),
                           ('square', [r for r in P['squares'] if r.x0 < system[0].x0 - 0.5 and r.width < 2.5 * sp])):
            for rect in rects:
                cover = [i for i, sd in enumerate(sysdata)
                         if rect.y0 - sp <= sd['staff'].top and sd['staff'].yb <= rect.y1 + sp]
                if not cover:
                    continue
                through = all(any(b[1] <= system[i].yb + 0.5 and b[2] >= system[i + 1].top - 0.5 for b in barls)
                              for i in cover[:-1])
                sysgroups.append(dict(symbol=sym, staves=cover, barthrough=through))
        # (a group found both ways, e.g. a square bracket drawn as one path of three lines, is one group)
        # (two lines of one bracket, LilyPond's thick line and the thin one beside it, are one group too)
        sysdata[0]['groups'] = []
        seen_ = {(g['symbol'], tuple(g['staves'])) for g in sysgroups}
        for g in thick_brackets:
            if (g['symbol'], tuple(g['staves'])) not in seen_:
                seen_.add((g['symbol'], tuple(g['staves'])))
                sysdata[0]['groups'].append(g)
        sysdata[0]['groups'] += sysgroups
        # a group's name ("Coro I"): left of the staves, at the middle of a bracket, between two staves, when each staff
        # of the group has a label of its own
        for g in sysdata[0]['groups']:
            sts = [system[i] for i in g['staves']]
            if len(sts) < 2:
                continue
            mid = (sts[0].top + sts[-1].yb) / 2
            for t in texts:
                ty = t['y'] - 0.3 * t['size']
                if t['kind'] not in (None, 'label') or t['x1'] > system[0].x0 + 0.5 or abs(ty - mid) > (4 if t.get('upwards') else 2) * sp \
                        or not re.search(r'[^\W\d_]', t['text']) or (any(s.top <= ty <= s.yb for s in sts) and not t.get('upwards')) \
                        or not all(any(u is not t for u in labels.get(id(s), ())) for s in sts):
                    continue
                g['name'] = t['text'].strip()
                t['kind'] = 'label'
                t.pop('staff', None)
                for s in sts:
                    if t in labels[id(s)]:
                        labels[id(s)].remove(t)
                break
        # braces: filled shapes, or brace glyphs (whose bbox is not their extent)
        merged = [r for r, brace in shapes if brace] + [
            pymupdf.Rect(g.x, brace_span(g, fnt)[0], g.bbox[2], brace_span(g, fnt)[1]) for g in mus
            if fnt.BRACE_HEIGHT and g.c in fnt.BRACE_GLYPHS and g.x < system[0].x0
            and system[0].top - sp <= g.y <= system[-1].yb + sp]
        for rect in merged:
            a = types.SimpleNamespace(rect=rect)
            inside = [sd for sd in sysdata if a.rect.y0 - sp <= sd['staff'].top and sd['staff'].yb <= a.rect.y1 + sp]
            if len(inside) < 2:
                continue
            for k, sd in enumerate(inside, 1):
                sd['staffno'] = k
                labels.pop(id(sd['staff']), None)
            for t in texts:
                if t['kind'] in (None, 'label', 'lyric') and t['x1'] < system[0].x0 + 0.5 \
                        and a.rect.y0 - sp <= t['y'] <= a.rect.y1 + sp:
                    t['kind'] = 'label'
                    t.pop('staff', None)
                    labels.setdefault(id(inside[0]['staff']), []).append(t)
            for sd in inside[1:]:
                sd['brace_first'] = inside[0]['staff']
        # dynamics: glyph runs, belonging to the nearest staff
        for sd in sysdata:
            sd['dyn'] = []
            sd['hairpins'] = []
        dg = sorted((g for st in system for g in by_staff[id(st)] if g.c in fnt.DYN or g.c in fnt.DYN_EXTRA),
                    key=lambda g: (round(g.y), g.x))
        runs = []
        for g in dg:
            # (the next glyph of a run starts right after the previous one, or inside its box when kerned (MuseScore 2's
            # "fp": the p 0.7 sp into the f's advance): one to its left, met next because heights are rounded, is
            # another dynamic)
            if runs and abs(runs[-1][-1].y - g.y) < 0.5 and runs[-1][-1].x < g.x \
                    and g.x - runs[-1][-1].bbox[2] < 0.5 * sp:
                runs[-1].append(g)
            else:
                runs.append([g])
        def split_run(r):
            # a run spelling no dynamic, made of dynamics side by side ("f mf", the mf 0.5 sp after the f):
            # the dynamics, the fewest; None if there are none
            if "".join(fnt.DYN[g.c] for g in r) in VALID_DYNAMICS:
                return [r]
            best = None
            for k in range(1, len(r)):
                if "".join(fnt.DYN[g.c] for g in r[:k]) in VALID_DYNAMICS:
                    rest = split_run(r[k:])
                    if rest and (best is None or 1 + len(rest) < len(best)):
                        best = [r[:k]] + rest
            return best
        pieces = []
        for r in runs:
            r = [g for g in r if g.c in fnt.DYN]  # without parentheses and spaces
            if r:
                pieces += split_run(r) or [r]
        for r in pieces:
            name = "".join(fnt.DYN[g.c] for g in r)
            if name not in VALID_DYNAMICS:
                log(f"{where}: dynamic {name!r} at x{r[0].x:.0f} not recognised; ignored")
                continue
            st = dyn_staff(r[0].y)
            sd = next(d for d in sysdata if d['staff'] is st)
            sd['dyn'].append((r[0].x, name, 'above' if r[0].y < st.center else 'below'))
        for xl, xr, y, kind in hairpins:
            if staff_of(y) not in system:
                continue
            st = min(system, key=lambda s: s.dist(y))
            next(d for d in sysdata if d['staff'] is st)['hairpins'].append(
                (kind, xl, xr, 'above' if y < st.center else 'below'))
        # tuplets: numbers (music-font digit glyphs, or italic text) -> beam group containing them,
        # else the nearest run of n notes/rests
        def match_number(st, sd, n, nx0, nx1, ny, as_text, strict=False):
            """Give tuplet number n (x nx0-nx1, height ny) the notes it stands for on staff st: True, or
            'text' (a number set as text that is no tuplet), or False (no notes). `strict`: only by what confirms
            it (a bracket, a beam group of n, a tremolo of n notes)."""
            def free(win):
                # notes and rests not already in a tuplet: a tuplet never applies twice (a number printed
                # under a measured tremolo has no notes of its own, and would take its neighbours')
                return all(not (it[2].get('tuplet') if it[1] == 'r' else it[2][0].tuplet) for it in win)
            gx = (nx0 + nx1) / 2
            items = sorted([(ch[0].x, 'c', ch) for ch in sd['chords']] + [(r['x'], 'r', r) for r in sd['rests']],
                           key=lambda it: it[0])
            # bracket: the two halves on each side of the number give the extent of the tuplet
            left = [h for h in P['hooks'] if nx0 - 1.5 * sp < h.x1 <= nx0 + 0.5 and h.y0 - sp < ny < h.y1 + sp]
            right = [h for h in P['hooks'] if nx1 - 0.5 <= h.x0 < nx1 + 1.5 * sp and h.y0 - sp < ny < h.y1 + sp]
            def fills(win):
                # n notes, or fewer of them making n equal units, the unit a plain value (a quarter and a half
                # under a 3: three quarters in the time of two)
                if len(win) == n:
                    return True
                durs = [it[2]['dur'] if it[1] == 'r' else it[2][0].dur for it in win]
                if not win or len(win) > n or any(d is None for d in durs):
                    return False
                unit = F(sum(durs)) / n
                return unit > 0 and unit.numerator & (unit.numerator - 1) == 0 \
                    and unit.denominator & (unit.denominator - 1) == 0 and all((F(d) / unit).denominator == 1 for d in durs)
            if left and right:
                bx0, bx1 = max(h.x1 for h in left), min(h.x0 for h in right)
                bx0 = min(h.x0 for h in left if h.x1 == bx0)
                bx1 = max(h.x1 for h in right if h.x0 == bx1)
                # (a note's head centre at or after the bracket's start: MuseScore 3 may start it there)
                win = [it for it in items if bx0 - 0.5 * sp <= it[0] + (it[2][0].w / 2 if it[1] == 'c' else 0)
                       and it[0] < bx1 - 0.3 * sp]
                if not fills(win):
                    # two voices under one bracket's extent: the bracket is the one of the voice on its
                    # side (above the staff: stems up and rests above the middle line)
                    above = ny < st.center
                    win = [it for it in win if (it[2]['y'] < st.center if it[1] == 'r' else
                                                (it[2][0].stem[2] < 0 if it[2][0].stem
                                                 else min(h.y for h in it[2]) < st.center)) == above]
                if fills(win) and free(win):
                    apply_tuplet_items(win, n)
                    return True
            groups_ = collections.defaultdict(list)
            for ch in sd['chords']:
                if ch[0].beam_rects:
                    groups_[id(ch[0].beam_rects[0])].append(ch)
            def beam_side(chs):
                # (strict: the number on the beam's side, beyond the stems' tips; a number at the heads may be the
                # staff's on the other side, over a beam group of n at the same x)
                return not strict or all((ny - c[0].stem[1]) * c[0].stem[2] > -1.5 * sp for c in chs)
            hit = [chs for chs in groups_.values() if len(chs) == n and not any(c[0].tuplet for c in chs)
                   and min(c[0].stem[0] for c in chs) - sp <= gx <= max(c[0].stem[0] for c in chs) + sp
                   and beam_side(chs)]
            if hit:
                apply_tuplet(hit[0], n)
                return True
            # a number at a single chord with tremolo strokes: its notes are the tremolo's (MuseScore writes six
            # 16ths of tremolo in a beat as a dotted quarter in a 6:4 tuplet): n of them (a dotted quarter with
            # two strokes: six 16ths), the number beyond the stem's tip (not at the head: the chord of the staff
            # below a number of the staff above)
            trem = [ch for ch in sd['chords'] if ch[0].tremolo and not ch[0].tuplet and ch[0].stem
                    and abs(ch[0].stem[0] - gx) < sp and ch[0].dur * 2 ** ch[0].tremolo == n
                    and (ny - ch[0].stem[1]) * ch[0].stem[2] > -0.5 * sp]
            if len(trem) == 1:
                apply_tuplet([trem[0]], n)
                return True
            if strict:
                return False
            if as_text:
                # a beam broken by the lyrics (vocal beaming): n consecutive notes of one value, two of them or more
                # beamed together, in one measure, the number centred over them (within a space)
                chs = sorted(sd['chords'], key=lambda ch: ch[0].x)
                for k in range(len(chs) - n + 1):
                    run = chs[k:k + n]
                    c = (run[0][0].x + run[-1][0].x + run[-1][0].w) / 2
                    if abs(c - gx) < sp and len({ch[0].dur for ch in run}) == 1 and not any(ch[0].tuplet for ch in run) \
                            and not any(run[0][0].x < b < run[-1][0].x for b in sd['bars']) \
                            and not any(run[0][0].x < r['x'] < run[-1][0].x for r in sd['rests']) \
                            and max(collections.Counter(id(ch[0].beam_rects[0]) for ch in run
                                                        if ch[0].beam_rects).values(), default=0) >= 2:
                        apply_tuplet(run, n)
                        return True
                return 'text'
            best = None
            for k in range(len(items) - n + 1):
                win = items[k:k + n]
                # (the notes of a tuplet are in one measure, and its number stands over them)
                if not free(win) or any(win[0][0] < b < win[-1][0] for b in sd['bars']) \
                        or not win[0][0] - sp <= gx <= win[-1][0] + 2 * sp:
                    continue
                c = (win[0][0] + win[-1][0]) / 2
                if best is None or abs(c - gx) < abs(best[0] - gx):
                    best = (c, win)
            if best is None or abs(best[0] - gx) > 4 * sp:
                return False
            apply_tuplet_items(best[1], n)
            return True

        missed = []
        for si, (st, sd) in enumerate(zip(system, sysdata)):
            tg = sorted((g for g in sd['glyphs'] if g.c in fnt.TUPLET_DIGITS), key=lambda g: g.x)
            runs_ = []
            for g in tg:
                if runs_ and abs(runs_[-1][-1].y - g.y) < 0.5 and g.x - runs_[-1][-1].bbox[2] < 0.3 * sp:
                    runs_[-1].append(g)
                else:
                    runs_.append([g])
            # (n, x0, x1, y middle, set as text: a fingering, say, unless a bracket or beam confirms it)
            nums = [(int("".join(str(fnt.TUPLET_DIGITS[g.c]) for g in r)), r[0].bbox[0], r[-1].bbox[2],
                     (r[0].bbox[1] + r[0].bbox[3]) / 2, r[0].font == fnt.TEXT_SYMBOL_FONT) for r in runs_]
            nums += [(int(t['text'].strip()), t['x0'], t['x1'], t['y'] - 0.35 * t['size'], False) for t in texts
                     if t['kind'] == 'tuplet' and staff_of(t['y']) is st]
            sd['unmatched_numbers'] = []
            for num in nums:
                n, nx0, _, _, as_text = num
                if as_text and n < 3:
                    sd['unmatched_numbers'].append((nx0, str(n)))
                    continue
                # what confirms a number (bracket, beam group, tremolo) on its staff or the neighbour on its side
                # before the nearest notes on its own (a triplet's number under a staff over the next one's chord)
                ny = num[3]
                sj = si - 1 if ny < st.top else si + 1 if ny > st.yb else None
                if match_number(st, sd, *num, strict=True) is True or (
                        sj is not None and 0 <= sj < len(system)
                        and match_number(system[sj], sysdata[sj], *num, strict=True) is True):
                    continue
                got = match_number(st, sd, *num)
                if got == 'text':
                    sd['unmatched_numbers'].append((nx0, str(n)))  # text, not a tuplet
                elif not got:
                    missed.append((si, num))
        for si, num in missed:
            # a number between two staves stands for the notes of the staff they reach towards it (a low
            # passage of the staff above): with none on its own staff, the neighbour on its side
            n, nx0, nx1, ny, as_text = num
            st = system[si]
            sj = si - 1 if ny < st.top else si + 1 if ny > st.yb else None
            if sj is None or not 0 <= sj < len(system) or match_number(system[sj], sysdata[sj], *num) is not True:
                log(f"{where}: tuplet {n} at x{(nx0 + nx1) / 2:.0f} without notes")
        # ties and slurs
        # (filled curves left of the staves are braces and bracket ends)
        match_arcs([a for a in arcs if staff_of((a.ya + a.yb) / 2) in system and a.rect.x0 > system[0].x0 - 0.5],
                   system, sysdata, sp, where, log, fnt.SLUR_TIPS)
        # lyrics
        for st, sd in zip(system, sysdata):
            lyrics_for_staff(st, sd, [t for t in texts if t.get('staff') is st], P['hl'], sp, where, log, lfnt)
        sysdata[0]['voltas'] = read_voltas(system, P, texts, sp)
        def first_event(sd):
            # x of the staff's first note or rest in the system (a line starting before it continues one
            # from the previous system)
            return min([ch[0].x for ch in sd['chords']] + [r['x'] for r in sd['rests']], default=sd['staff'].x1)
        # expressions, rehearsal marks, tempo (texts nearest to this system): to the staff below them
        for sd in sysdata:
            sd['words'] = list(sd.get('unmatched_numbers', []))
        # a text line right under another one of its style, starting at its x, continues it (one text of two lines)
        def text_staff(t):
            return t.get('system_staff') or staff_of(t['y'])
        for t in sorted((t for t in texts if t['kind'] is None and text_staff(t) in system), key=lambda t: -t['y']):
            up = [u_ for u_ in texts if u_['kind'] is None and u_ is not t and abs(u_['x0'] - t['x0']) < 1
                  and u_['font'] == t['font'] and u_['size'] == t['size'] and 0 < t['y'] - u_['y'] <= 1.5 * t['size']]
            if up:
                u_ = max(up, key=lambda u_: u_['y'])
                u_['text'] = u_['text'].rstrip() + '\n' + t['text'].strip()
                t['kind'] = 'used'
        for t in texts:
            if t['kind'] not in (None, 'tempo') or text_staff(t) not in system:
                continue
            if fnt.dyn_above_bias or DYNAMIC_TEXT.match(t['text'].strip()):
                # placed like dynamics: a gradual dynamic written as a word, or any text with the program's
                # dynamics placement (Finale: below their staff by default)
                st = dyn_staff(t['y'])
            else:
                below = [s_ for s_ in system if s_.top > t['y'] - 1.5 * sp]
                st = min(below, key=lambda s_: s_.top) if below else system[-1]
            sd = next(d for d in sysdata if d['staff'] is st)
            if t['kind'] == 'tempo':
                x0, label, extra = t['tempo']
                sd['words'].append((x0, label, 'tempo', extra))
            elif t['boxed']:
                # (a number may be a measure number, as Capella boxes them: `common.boxed_numbers`)
                sd['words'].append((t['x0'], t['text'].strip(), 'rehearsal'))
            else:
                # a dashed line right after the text ("rit. - - -") makes it a text line
                ln = [d for d in dashed if abs(d[2] - t['y']) < sp and -0.5 < d[0] - t['x1'] < 2 * sp]
                if ln:
                    d = min(ln, key=lambda d: d[0])
                    dashed.remove(d)
                    # (at a system's start, a text in parentheses, "(dim.)", continues a line from the previous
                    # system: MuseScore repeats its text so)
                    txt = t['text'].strip()
                    cont = txt.startswith('(') and txt.endswith(')') and t['x0'] < first_event(sd)
                    sd['hairpins'].append(('dashes', t['x0'], d[1], 'above' if t['y'] < st.center else 'below',
                                           txt[1:-1].strip() if cont else txt, cont))
                else:
                    # (x, text, kind, extra, placement): readers put a text without placement below the staff
                    sd['words'].append((t['x0'], t['text'].strip(), None, None,
                                        'above' if t['y'] < st.center else 'below'))
            t['kind'] = 'used'
        # dashed lines without text (e.g. continued from the previous system)
        for x0, x1, y in [d for d in dashed if staff_of(d[2]) in system]:
            # (mostly the continuation of a "cresc."/"dim." line: placed like dynamics)
            st = dyn_staff(y)
            next(d for d in sysdata if d['staff'] is st)['hairpins'].append(
                ('dashes', x0, x1, 'above' if y < st.center else 'below', None,
                 x0 < first_event(next(d for d in sysdata if d['staff'] is st))))
        # staff labels (part names)
        for st, sd in zip(system, sysdata):
            lst = st if 'brace_first' not in sd else sd['brace_first']
            sd['label'] = " ".join(t['text'].strip() for t in sorted(labels.get(id(lst), []), key=lambda t: t['y']))
        return sysdata

    # a text line in the gap between two systems whose text and line end stand at the x of one of the upper
    # system's ("dim." under each staff of an ensemble's system: the last one nearer the next system) is the upper
    # system's
    def text_line(t):
        ln = [d for d in P['dashed'] if abs(d[2] - t['y']) < sp and -0.5 < d[0] - t['x1'] < 2 * sp]
        return min(ln, key=lambda d: d[0]) if ln else None
    for upper, lower in zip(systems, systems[1:]):
        for t in texts:
            if t['kind'] is not None or not upper[-1].yb < t['y'] < lower[0].top or staff_of(t['y']) not in lower:
                continue
            d = text_line(t)
            if d and any(u is not t and u['kind'] is None and u['text'].strip() == t['text'].strip()
                         and abs(u['x0'] - t['x0']) < 1 and staff_of(u['y']) in upper
                         and text_line(u) and abs(text_line(u)[1] - d[1]) < 1 for u in texts):
                t['system_staff'] = upper[-1]
    out, groups = [], []
    for si, system in enumerate(systems):
        msgs = []

        def log_(m):
            msgs.append(m)
            log(m)
        sysdata = read_system(si, system, fnt, lfnt, texts, labels, P['dashed'], groups, log_)
        try:
            sysdata[0]['assessment'], habits['meter'] = assess_system(sysdata, msgs, habits.get('meter'))
        except Exception as e:  # (a side channel: never a reason for the reading to fail)
            sysdata[0]['assessment'] = dict(error=f"{type(e).__name__}: {e}", total=None)
        out.append(sysdata)
    header = [t for t in texts if t['kind'] == 'header']
    return out, (groups[0] if groups else None), dict(header=header, width=P['width'],
                                                      extent=kept_extent(staves, mus, texts, sp, P))


def _meter_len(t):
    """Quarters in a measure of the time signature `t` = (x, num, den[, symbol[, printed numerator]]) of
    `sd['times']` (num is already the sum of an additive numerator, 2+3+2+3)."""
    return F(t[1] * 4, t[2])


def assess_system(sysdata, msgs, meter=None, tol=1.0):
    """Self-assessment of one system's reading, without any reference: (assessment, meter in force at its
    end). `msgs`: the warnings logged while reading it; `meter`: quarters per measure in force at its start
    (from the earlier systems), None if unknown. The assessment is a dict:
    - 'rhythm': staff measures whose voices don't fit (a voice overfull, or no voice filling the measure
      inside the system; a voice entering or leaving mid-measure is merged as `common.single_voice_runs`
      will); with no meter known yet, staff measures disagreeing with the system's other staves;
    - 'onsets': events printed at one x on two staves with different onsets (voice 1, filled measures);
    - 'warnings': {category: count}, the warnings' texts without their place and numbers;
    - 'where': [(staff, measure of the system (both from 1), found, expected)] for rhythm and onsets;
    - 'total': lower is better, 0 = nothing to object.
    Local: it reads only this system (and the meter carried from the earlier ones)."""
    def dur(k, o):
        return o['dur'] if k == 'r' else o[0].dur
    nmeas = max(len(sd['bars']) or 1 for sd in sysdata)
    # the meter of each measure of the system: a time signature in it on any staff, else the one before
    meters = []
    for mi in range(nmeas):
        for sd in sysdata:
            st, bars = sd['staff'], sd['bars']
            a = st.x0 if mi == 0 else (bars[mi - 1] if mi - 1 < len(bars) else None)
            b = bars[mi] if mi < len(bars) else st.x1
            ts = [t for t in sd['times'] if a is not None and a - 2 <= t[0] < b]
            if ts:
                meter = _meter_len(ts[0])
                break
        meters.append(meter)
    vals = collections.defaultdict(dict)  # measure index -> {staff index: longest voice}
    firsts = collections.defaultdict(dict)  # measure index -> {staff index: (x, onset) of voice 1's events}
    for si_, sd in enumerate(sysdata):
        st, bars = sd['staff'], sd['bars']
        starts = [st.x0] + bars[:-1] if bars else [st.x0]
        ends = bars if bars else [st.x1]
        items = [('c', ch[0].x, ch) for ch in sd['chords']] + [('r', r['x'], r) for r in sd['rests']]
        for mi, (a, b) in enumerate(zip(starts, ends)):
            ev = sorted((it for it in items if a - 1 <= it[1] < b - 1), key=lambda it: it[1])
            if not ev or (len(ev) == 1 and ev[0][0] == 'r'):
                continue
            moved = {id(o) for _, _, o in (common.lone_voice_run(ev, meters[mi]) if meters[mi] else [])}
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
            bad = {s_ for s_, d in v.items() if d > m_ or (d < m_ and not (edge and agree))}
            want = m_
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


def apply_tuplet_items(items, n):
    """n-tuplet over (x, 'c'|'r', chord|rest) items."""
    apply_tuplet([it[2] for it in items if it[1] == 'c'], n)
    normal = 1 << (n.bit_length() - 1)
    for it in items:
        if it[1] == 'r':
            it[2]['dur'] *= F(normal, n)
            it[2]['tuplet'] = (n, normal)


def multi_rests(staves, hl, barls, beams, mus, texts, sp, fnt):
    """Multi-measure rests: a thick horizontal bar (H-bar, 0.4 to 1.5 spaces thick, longer than 3) on a staff's
    middle line, usually closed by a short vertical stroke at each end (2 spaces tall, centred on the middle line:
    not barlines), with the number of measures above the staff over its middle (time-signature digits of the music
    font, or a text). {id(staff): [dict(x0, x1, n, ends, digits, beam)]}; the number's text spans become 'used'."""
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
            # the number: digits centred over the bar, above the staff (within 4 spaces)
            mid = (a + b) / 2
            digits = sorted((g for g in mus if g.c in fnt.TIME_DIGITS and st.top - 4 * s < g.y < st.top + 0.5 * s
                             and abs(g.x - mid) < 3 * s), key=lambda g: g.x)
            n = int(''.join(str(fnt.TIME_DIGITS[g.c]) for g in digits)) if digits else None
            if n is None:
                ts = [t for t in texts if t['text'].strip().isdigit() and st.top - 4 * s < t['y'] < st.top + 0.5 * s
                      and abs((t['x0'] + t['x1']) / 2 - mid) < 2 * s]
                if ts:
                    n = int(ts[0]['text'].strip())
                    ts[0]['kind'] = 'used'
            if not n:
                continue
            ends = [v for v in barls if (abs(v[0] - a) < 1 or abs(v[0] - b) < 1) and v[2] - v[1] < 3.5 * s
                    and abs((v[1] + v[2]) / 2 - st.center) < 0.5 * s]
            out.setdefault(id(st), []).append(dict(x0=a, x1=b, n=n, ends=ends, digits=digits, beam=beam))
    return out


def staff_barlines(st, barls, sp):
    """The verticals crossing the whole staff (its barlines, as `parse_staff` takes them)."""
    return [v for v in barls if v[1] <= st.bar0 + 0.2 * sp and v[2] >= st.bar1 - 0.2 * sp and st.x0 + 0.5 < v[0] <= st.x1 + 0.5]


def tick_barlines(system, barls, sp, thin=(), mensur=None):
    """Barlines of early-music editions that don't cross the staves: short ones (tick or short styles: a stroke
    of barline width shorter than the staff, within it or across its top line, at the same x on every staff of
    the system) and ones between the staves (Mensurstriche, across every gap). Returned as verticals over
    each staff. `mensur`, a list, gets (x, staff) of the Mensurstriche."""
    def ticks(st):
        return [v for v in barls if 1 * sp < v[2] - v[1] < 3.5 * sp and st.top - 1.5 * sp < v[1] and v[2] < st.yb + 0.5 * sp
                and st.x0 + 0.5 < v[0] <= st.x1 + 0.5]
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
                and a.x0 + 0.5 < v[0] <= a.x1 + 0.5]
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
                    and st.x0 + 0.5 < x <= st.x1 + 0.5:
                w = next(v[3] for v in barls if abs(v[0] - x) < 1)
                out.append((x, st.top, st.yb, w))
    return out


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


def parse_staff(st, gs, stems, barls, beams, sp, hsize, where, log, fnt, align_sp=None):
    """Clef, signatures, barlines, chords and rests of one staff of one system."""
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
    # noteheads; small ones (grace or cue notes) are read like the others, then set apart (see below)
    heads = []
    for g in gs:
        if g.c in fnt.NOTEHEADS:
            heads.append(common.Note(g, fnt.NOTEHEADS[g.c], round((st.yb - g.y) / (sp / 2))))
            heads[-1].grace = bool(hsize and g.size < 0.85 * hsize)
            heads[-1].shape = fnt.HEAD_SHAPES.get(g.c)
    for h in heads:
        h.w = h.g.bbox[2] - h.g.bbox[0]
        h.clef = st.clef_at(h.x)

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
            times.append((g.x,) + fnt.TIME_SYMBOLS[g.c])
    # a range indication (ambitus) after the clef and key, before the opening time signature (MuseScore):
    # noteheads cannot come before it, they and their accidentals are not music
    t0 = min((t[0] for t in times if not any(st.x0 + 0.5 < b < t[0] for b in bars)), default=None)
    if t0 is not None and any(h.x < t0 for h in heads):
        heads = [h for h in heads if h.x >= t0]
        accs = [g for g in accs if g.x >= t0 or id(g) in keyset]
    # accidentals on notes: nearest free accidental to the left at the same height
    at_head = collections.defaultdict(list)
    for g in accs:
        if id(g) in keyset:
            continue
        cand = [h for h in heads if abs(h.y - g.y) < 0.3 * sp and 0 < h.x - g.x < 5 * sp]
        if cand:
            h = min(cand, key=lambda h: h.x - g.x)
            at_head[id(h)].append(g)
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
            elif far := [h for h in heads if abs(h.y - g.y) < 0.3 * sp and h.acc is None and 0 < h.x - g.x < 8 * sp
                         and not any(g.x < o.x < h.x - 1.2 * o.w for o in heads)]:
                # (the farthest of a wide chord's columns of accidentals)
                h = min(far, key=lambda h: h.x)
                h.acc, h.acc_x = fnt.ACCID[g.c], g.x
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
    # chords: heads sharing a stem; stemless heads (whole notes) by x
    hstem = {}
    taken = {}
    for h in heads:
        cands = []

        def right_edge(x, h=h):
            return h.x + 0.6 * h.w <= x <= h.x + h.w + 0.6
        for v in stems:
            x, y0, y1, w = v
            if y0 - 0.6 * sp <= h.y <= y1 + 0.6 * sp:
                # (the right edge: glyph boxes may include side bearing (Opus), so the stem may be up to
                # 40% of the width inside it)
                if right_edge(x) and y0 < h.y - sp:                    # stem up, on the right of the head
                    cands.append((min(abs(x - (h.x + h.w)), 0.59), v, -1))
                elif abs(x - h.x) < 0.6 and y1 > h.y + sp:            # stem down, on the left
                    cands.append((abs(x - h.x), v, 1))
                elif abs(x - h.x) < 0.6 and y0 < h.y - sp:            # head on the right of an up stem (second)
                    cands.append((0.5 + abs(x - h.x), v, -1))
                elif right_edge(x) and y1 > h.y + sp:                  # head on the left of a down stem (second)
                    cands.append((0.5 + min(abs(x - (h.x + h.w)), 0.59), v, 1))
                elif h.shape and abs(x - (h.x + h.w / 2)) < 0.15 * h.w and max(h.y - y0, y1 - h.y) > 2 * sp \
                        and min(abs(h.y - y0), abs(h.y - y1)) < sp:     # at the middle of a triangle (Maestro)
                    cands.append((0.5, v, -1 if h.y - y0 > y1 - h.y else 1))
        # a head between the stem of its own column, going up at its right edge, and one going down there, of the next
        # chord a step away (two voices set tight): its column's
        own = [c for c in cands if c[2] < 0 and right_edge(c[1][0])
               and any(k is not h and abs(k.x - h.x) < 0.3 and abs(k.y - c[1][2]) < 0.6 * sp for k in heads)]
        if own:
            cands = [c for c in cands if c in own or not (c[2] > 0 and right_edge(c[1][0]))]
        # prefer a stem that ends at this head over one that only passes through it (crossed voices)
        # ... and a stem whose tip is well beyond this head (a stem reaches ~3 sp past its last head)
        cands = [(c + (0.3 if abs(h.y - (v_[2] if d_ < 0 else v_[1])) > 0.6 * sp else 0)
                  + (0.3 if abs(h.y - (v_[1] if d_ < 0 else v_[2])) < 2 * sp else 0), v_, d_) for c, v_, d_ in cands]
        # a notehead printed twice at one place (Finale: a note shared by two voices) has one stem per copy
        pos = (round(h.x), round(h.y))
        cands = [c for c in cands if id(c[1]) not in taken.get(pos, set())] or cands
        if cands:
            _, v, d = min(cands, key=lambda c: c[0])
            hstem[id(h)] = (v, d)
            taken.setdefault(pos, set()).add(id(v))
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
            cand = [h for h in heads if 0 < g.x - (h.x + h.w) < 2.5 * sp and -0.8 * sp <= g.y - h.y <= 0.6 * sp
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
    # rhythm
    for ch in chords:
        h0 = ch[0]
        nbeam = 0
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
                prev = ym
            ch_beams = kept
            nbeam = len(ch_beams)
            # a flag on the stem: its origin at the tip, or along the stem above the head's own space
            # (NoteWorthy's stem-up flags have their origin 2 sp below the tip)
            # Flags stacked on one stem add up: Finale draws a 16th as the 8th flag and an extension flag, a
            # 32nd with two extensions (each piece is `flag` 1 in its tables).
            toward = 1 if hy > ye else -1
            flags = {(g.c, round(g.y, 1)): fnt.FLAGS[g.c] for g in gs
                     if g.c in fnt.FLAGS and ((abs(g.x - sx) < 1 and (
                         abs(g.y - ye) < 1.5 * sp or 0 < (g.y - ye) * toward < abs(hy - ye) - 0.75 * sp))
                         or (fnt.FLAG_AT_HEAD and any(abs(g.x - h.x) < 1 and abs(g.y - h.y) < 0.3 * sp for h in ch)))}
            nbeam = max(nbeam, sum(flags.values()))
        # tremolo glyphs (`TREMOLOS`: strokes drawn as one glyph, Maestro's '@'): across the stem between head and
        # tip, or, without a stem, over or under the head (a whole note's)
        x_at = h0.stem[0] if h0.stem else h0.x + (h0.g.bbox[2] - h0.g.bbox[0]) / 2
        ys = [h.y for h in ch] + ([h0.stem[1]] if h0.stem else [])
        y0, y1 = (min(ys), max(ys)) if h0.stem else (min(ys) - 3 * sp, max(ys) + 3 * sp)
        strokes += sum(fnt.TREMOLOS[g.c] for g in gs if g.c in fnt.TREMOLOS
                       and g.bbox[0] - 0.5 <= x_at <= g.bbox[2] + 0.5 and y0 - 0.5 * sp <= g.y <= y1 + 0.5 * sp)
        for h in ch:
            h.dots = sum(1 for g in gs if g.c == fnt.DOT and dot_owner.get(id(g)) == id(h))
        dots = max(h.dots for h in ch)
        dur = common.BASE_DUR[h0.kind] / (2 ** nbeam) * (2 - F(1, 2 ** dots))
        for h in ch:
            h.beams, h.dur, h.chord = nbeam, dur, ch
            h.tremolo = strokes
            h.beam_rects = h.all_beams = ch_beams
            h.beam_types = []
            h.flag_beams = nbeam if not ch_beams else 0
    # a long beam reaching a single chord of this staff belongs to another staff (a stem of this staff
    # ending on a beam of the next one, Capella)
    usage = collections.Counter(id(r) for ch in chords for r in ch[0].beam_rects)
    for ch in chords:
        lone = [r for r in ch[0].beam_rects if usage[id(r)] == 1 and r.x1 - r.x0 > 2.5 * sp]
        if lone:
            rects = [r for r in ch[0].beam_rects if r not in lone]
            nbeam = max(len(rects), ch[0].flag_beams)
            dots = max(h.dots for h in ch)
            dur = common.BASE_DUR[ch[0].kind] / (2 ** nbeam) * (2 - F(1, 2 ** dots))
            for h in ch:
                h.beams, h.dur, h.beam_rects = nbeam, dur, rects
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
            a.tremolo2, b.tremolo2 = ('start', len(strokes)), ('stop', len(strokes))
    set_beam_types(chords)
    # cue notes: small chords in a measure without any normal-size chord (an instrumental part's cue of another
    # part over its rests): read as notes of their measure (`Note.cue`), in its time
    def measure_of(x):
        return sum(1 for b in bars if b < x - 1)
    normal = {measure_of(ch[0].x) for ch in chords if not ch[0].grace}
    for ch in chords:
        if ch[0].grace and measure_of(ch[0].x) not in normal:
            for h in ch:
                h.grace, h.cue = False, True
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
        else:
            for h in ch:
                log(f"{where}: small notehead (grace/cue note) at x{h.x:.0f} ignored")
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
            continue
        if a == 'arpeggio':
            # (a column of wiggle segments, rotated: only their origins count) the chord just right of it, its
            # heads within the column's height
            nxt = [ch for ch in chords if 0 < ch[0].x - g.x < 2.5 * sp
                   and min(h.y for h in ch) - 1.5 * sp < g.y < max(h.y for h in ch) + 1.5 * sp]
            if nxt:
                ch = min(nxt, key=lambda ch: ch[0].x)
                if 'arpeggio' not in ch[0].artic:
                    ch[0].artic.append('arpeggio')
            continue
        if a == 'falloff':
            # a wavy line (segments) starting right after a chord: a fall-off glissando from it
            prev = [ch for ch in chords if 2 * sp < g.x - ch[0].x < 5.5 * sp]
            if prev and 'falloff' not in prev[-1][0].artic:
                prev[-1][0].artic.append('falloff')
            continue
        cand = [ch for ch in chords if abs(ch[0].x + ch[0].w / 2 - gx) < 1.2 * sp]
        if a.startswith('fermata'):
            # over a final note printed as two breves side by side: on the second, where it ends
            cand = [c for ch in chords for c in chords
                    if 0 < c[0].x - ch[0].x < 1.5 * ch[0].w and ch[0].x < gx < c[0].x + c[0].w
                    and all(h.kind == 'breve' for h in ch + c)
                    and sorted(h.steps for h in c) == sorted(h.steps for h in ch)] or cand
        if cand:
            # (one glyph may draw several: "accent staccato")
            min(cand, key=lambda ch: abs(ch[0].x + ch[0].w / 2 - gx))[0].artic.extend(a.split())
        elif a.startswith('fermata'):
            rest_fermatas.append((gx, a))  # over a rest (below, once rests are read), or a barline
    # rests
    rests = []
    for g in gs:
        if g.c in fnt.RESTS:
            if hsize and g.size < 0.85 * hsize:
                continue
            dots = len([d for d in gs if d.c == fnt.DOT and 0 < d.x - g.bbox[2] < 2 * sp and abs(d.y - g.y) < 1.5 * sp])
            rests.append(dict(x=g.x, y=g.y, dur=fnt.RESTS[g.c] * (2 - F(1, 2 ** dots)), glyph=g.c,
                              w=g.bbox[2] - g.bbox[0]))
    # a fermata with no note under it: over the rest aligned with it, else over the barline at its x (the
    # measure's end, a pause at a phrase end: MusicXML <barline><fermata>)
    bar_fermatas = {}
    for gx, a in rest_fermatas:
        cand = [r for r in rests if abs(r['x'] + r['w'] / 2 - gx) < 1.2 * sp]
        if cand:
            min(cand, key=lambda r: abs(r['x'] + r['w'] / 2 - gx))['fermata'] = a
            continue
        near_bars = [b for b in bars if abs(b - gx) < sp]
        if near_bars:
            bar_fermatas[min(near_bars, key=lambda b: abs(b - gx))] = a
            continue
        # neither: at the end of a line drawn from the chord before it (a fall-off), that chord's, if no rest or
        # barline stands between them
        prev = [ch for ch in chords if ch[0].x < gx]
        if prev and 'falloff' in prev[-1][0].artic and not any(prev[-1][0].x < x < gx for x in [r['x'] for r in rests] + list(bars)):
            prev[-1][0].artic.append(a)
    # unknown glyphs
    # (to read a new glyph, add it to its family's data file, fonts/data/*.toml: see `ungrave-glyphs`)
    from .fonts import tables  # (here: the font modules import this one)
    known = tables.known(fnt, tables.STAFF_ROLES)
    unknown = collections.Counter((f"U+{ord(g.c):04X}" if len(g.c) == 1 else repr(g.c)) for g in gs if g.c not in known)
    for c, n in sorted(unknown.items()):
        log(f"{where}: unknown glyph {c} x{n} not read")
    return dict(bars=bars, barstyles=barstyles, bar_fermatas=bar_fermatas, repeats=repeats, dotted=sorted(dotted), chords=chords, rests=rests, times=times, keychanges=keychanges,
                time_on_change=True)


def slur_tips(a, h, sp):
    """An arc starting at head h like a MuseScore slur, not a tie: its tip over the head's centre and
    0.85 sp or more from it (a tie's tip is 0.73 sp off, past the centre: 0.55-0.64 of the head width)."""
    return abs((a.xa - h.x) / h.w - 0.5) < 0.03 and abs(a.ya - h.y) >= 0.85 * sp


def match_arcs(arcs, system, sysdata, sp, where, log, slur_tips_=False):
    """Ties connect two consecutive notes of the same pitch; any other arc is a slur. An arc running
    off the end of the system starts a tie/slur continued on the next one; an arc starting before the
    first note ends one from the previous system. `slur_tips_`: an arc whose tips are placed like a slur's
    is a slur even between equal pitches (MuseScore, see `slur_tips`)."""
    for a in arcs:
        ym = (a.ya + a.yb) / 2
        st = min(system, key=lambda s: s.dist(ym))
        # (an arc off its staff, a tie under a low note on ledger lines, may be nearer the next staff: it is the
        # staff's whose noteheads its tips touch, when that one's are more than the nearest staff's)
        def touched(s):
            hs = [h for d in sysdata if d['staff'] is s for ch in d['chords'] for h in ch]
            return sum(any(abs(x - (h.x + h.w / 2)) < 1.5 * sp and abs(y - h.y) < 1.5 * sp for h in hs)
                       for x, y in ((a.xa, a.ya), (a.xb, a.yb)))
        near, best = st, max(system, key=lambda s: (touched(s), s is st))
        st = best
        if not touched(best):
            # (an arc from the previous system ends before the first chord's accidentals, out of their heads' reach:
            # it is another staff's than the nearest when the heads it ends at are clearly that one's, notes on ledger
            # lines)
            def ends_at(s):
                hs = [h for d in sysdata if d['staff'] is s for ch in d['chords'] for h in ch]
                x0 = min((h.x for h in hs), default=None)
                if x0 is None or not a.xa < x0 - sp or not -2 * sp < x0 - a.xb < 8 * sp:
                    return 1e9
                return min(abs(h.y - a.yb) for h in hs if h.x < x0 + 1.5 * sp)
            cand = min(system, key=ends_at)
            if ends_at(cand) < 2 * sp and ends_at(near) > ends_at(cand) + sp:
                st = cand
        sd = next(d for d in sysdata if d['staff'] is st)
        # (grace chords too: an arc may start or end on one; never a tie, see below)
        chords = sd['chords'] + [g for ch in sd['chords'] for g in ch[0].graces]
        if not chords:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} on a staff without notes")
            continue

        def cx(ch):
            # (the middle of all its heads: a chord with a second has a head beside the others)
            return (ch[0].x + max(h.x + h.w for h in ch)) / 2
        def vo(ch):
            return getattr(ch[0], 'voice', 1)
        # with several voices, chords at the same x are told apart by height
        wy = 0.3 if len({vo(ch) for ch in chords}) > 1 else 0

        def tie_targets(L_, a):
            """Chords a tie from L_ may end on: the next chord of its voice (near the arc end); with
            several voices also another voice's chord at the very next onset."""
            same_v = [ch for ch in ordered if vo(ch) == vo(L_)]
            i = same_v.index(L_)
            nxt = [same_v[i + 1]] if i + 1 < len(same_v) else []
            if not wy:
                return [ch for ch in nxt if abs(cx(ch) - a.xb) < 3 * sp]
            nxt_own = cx(nxt[0]) if nxt else float('inf')
            nxt_any = min((cx(ch) for ch in ordered if cx(ch) > cx(L_) + 0.5), default=float('inf'))
            return [ch for ch in nxt if abs(cx(ch) - a.xb) < 3 * sp] + [
                ch for ch in ordered if vo(ch) != vo(L_) and cx(L_) + 0.5 < cx(ch) <= min(nxt_own, nxt_any + 0.5 * sp) + 0.5
                and abs(cx(ch) - a.xb) < 3 * sp]
        # chord at each end: nearest by x (tips are near the head or its stem)
        L = min(chords, key=lambda ch: abs(cx(ch) - a.xa) + wy * min(abs(h.y - a.ya) for h in ch))
        R = min(chords, key=lambda ch: abs(cx(ch) - a.xb) + wy * min(abs(h.y - a.yb) for h in ch))
        first_x = min(cx(ch) for ch in chords)
        last_x = max(cx(ch) for ch in chords)
        starts_before = a.xa < first_x - 1.5 * sp
        # (an arc ending clearly past the last note's centre has nothing to end on in this system: MuseScore
        # stops such an arc a little before the closing barline)
        ends_after = a.xb > last_x + 1.0 * sp or a.xb > st.x1 - 0.3 * sp
        if starts_before and ends_after:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} spans the whole system; ignored")
            continue
        if not starts_before and abs(cx(L) - a.xa) > 3 * sp:
            log(f"{where}: unmatched arc start at x{a.xa:.0f}")
            continue
        # (an arc from the previous system ends before the accidentals of the first chord, a wide cluster's a few
        # columns of them)
        if not ends_after and abs(cx(R) - a.xb) > 3 * sp and not (
                starts_before and 0 < cx(R) - a.xb < 8 * sp and cx(R) < first_x + 0.5 * sp):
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
            nxt = [ch for ch in ordered if cx(ch) > cx(L) + 0.5 and vo(ch) == vo(L)]
            if not nxt and not (slur_tips_ and slur_tips(a, hL, sp)):
                # last chord: tie or slur into the next system; decided later (see resolve_open_arcs)
                hL.open_arcs = getattr(hL, 'open_arcs', 0) + 1
                continue
            # an arc starting before the last note and running off the system: slur, ended by the
            # continuation arc on the next system (or, without one, on the last chord it reaches: Encore ends a
            # slur a little past its last note; see resolve_open_arcs)
            hL.slur_start += 1
            last = max((ch for ch in ordered if vo(ch) == vo(L)), key=cx)
            if cx(last) > cx(L) + 0.5:
                hL.runs_off = getattr(hL, 'runs_off', []) + [min(last, key=lambda h: abs(h.y - a.yb))]
            continue
        if L is R:
            log(f"{where}: arc {a.xa:.0f}-{a.xb:.0f} starts and ends on one chord")
            continue
        # tie: a level arc from a notehead to the notehead of the same pitch in the next chord (of its
        # voice), each end at its own notehead (the one of its chord nearest to it); when two voices
        # have a chord where the arc starts, either may hold the tie
        tied = False
        if abs(a.ya - a.yb) < 0.5 * sp:
            dmin = min(abs(cx(ch) - a.xa) for ch in chords)
            starts = sorted((ch for ch in chords if abs(cx(ch) - a.xa) <= dmin + 0.5 * sp),
                            key=lambda ch: min(abs(h.y - a.ya) for h in ch))
            for L_ in starts:
                for T in tie_targets(L_, a):
                    x = min(L_, key=lambda h: abs(h.y - a.ya))
                    y = min(T, key=lambda h: abs(h.y - a.yb))
                    if x.tie_start:  # (two heads on one staff position, G flat and G natural: a tie each)
                        x = next((h for h in L_ if h.steps == x.steps and not h.tie_start), x)
                        y = next((h for h in T if h.steps == y.steps and not h.tie_stop), y)
                    # (the arc may stand well above or below the heads, e.g. on the stem side: Sibelius)
                    if x.steps == y.steps and not x.tie_start and abs(x.y - a.ya) < 2.5 * sp and not (x.grace or y.grace) \
                            and not (slur_tips_ and slur_tips(a, x, sp)):
                        x.tie_start = True
                        y.tie_stop = True
                        tied = True
                        break
                if tied:
                    break
        if tied:
            continue
        if wy and abs(a.ya - a.yb) < 0.5 * sp and not any(vo(ch) == vo(L) and cx(ch) > cx(L) + 0.5 for ch in chords):
            # a level arc from the last note of its voice, ending near another voice's chord it can't be
            # tied to: it continues into the next system (Sibelius ends such ties well before the end)
            h = min(L, key=lambda h: abs(h.y - a.ya))
            h.open_arcs = getattr(h, 'open_arcs', 0) + 1
            continue
        hl_, hr_ = min(L, key=lambda h: abs(h.y - a.ya)), min(R, key=lambda h: abs(h.y - a.yb))
        hl_.slur_start += 1
        hr_.slur_stop += 1
        # both ends known: the slur is paired by its arc, not by order (a slur inside another one)
        # (a number of its own in the process: an id() would be reused by a later page's arcs)
        key = next(ARC_KEYS)
        if getattr(a, 'dashed', False):
            key = ('dashed', key)
        hl_.slur_keys_start.append(key)
        hr_.slur_keys_stop.append(key)


def resolve_open_arcs(parts):
    """Arcs crossing a system break: the last notes of system N count their `open_arcs`, and the notes
    of system N+1 reached by a continuation arc count `pending_cont`. An open arc to a note of the same
    pitch on the next chord, which a continuation reaches, is a tie (at most one per note); any other
    is a slur (its stop was already counted on the continuation's note)."""
    for ms in parts:
        byvoice = collections.defaultdict(list)
        for m in ms:
            for kind, x, obj in m['events']:
                if kind == 'c':
                    byvoice[common.voice_of(kind, obj)].append(obj)
        # all chords in time order, to find a tie continued in another voice (Finale layers)
        timeline = []
        for mi, m in enumerate(ms):
            for kind, x, obj in m['events']:
                if kind == 'c':
                    timeline.append((mi, x, obj))
        for evs in byvoice.values():
            for i, ch in enumerate(evs):
                for h in ch:
                    for _ in range(getattr(h, 'open_arcs', 0)):
                        nxt = evs[i + 1] if i + 1 < len(evs) else []
                        same = [y for y in nxt if y.steps == h.steps and getattr(y, 'pending_cont', 0)]
                        if not same:
                            # the continuation may be in the other voice: first chord of the next
                            # measure with that pitch and a continuation arc
                            mi = next(k for k, x, o in timeline if o is ch)
                            same = [y for k, x, o in timeline if k == mi + 1 for y in o
                                    if y.steps == h.steps and getattr(y, 'pending_cont', 0)][:1]
                        if not same and not h.tie_start and len(ch) > 1 \
                                and sum(getattr(q, 'open_arcs', 0) for q in ch) > len(ch):
                            # more arcs than notes: a tie each and a slur, though the next system shows no
                            # continuation of this note's
                            y = next((y for y in nxt if y.steps == h.steps and not y.tie_stop), None)
                            if y:
                                h.tie_start = y.tie_stop = True
                                continue
                        if same and not h.tie_start:
                            h.tie_start = True
                            same[0].tie_stop = True
                            same[0].slur_stop -= 1
                            same[0].pending_cont -= 1
                        else:
                            h.slur_start += 1
        # a slur running off a system whose next system has no continuation arc in this part ends on the last chord
        # it reached in its own system
        def system_of(m):
            return m['where'].split(' ')[:2]
        notes_by_sys = collections.defaultdict(list)
        for m in ms:
            notes_by_sys[tuple(system_of(m))] += [h for kind, x, o in m['events'] if kind == 'c' for h in o]
        order = list(notes_by_sys)
        for k, key in enumerate(order):
            nxt = notes_by_sys[order[k + 1]] if k + 1 < len(order) else []
            if any(getattr(y, 'pending_cont', 0) > 0 for y in nxt):
                continue
            for h in notes_by_sys[key]:
                for end in getattr(h, 'runs_off', ()):
                    end.slur_stop += 1


def dyn_anchor(systems, mus, texts, sp, fnt, habits):
    """Learn on which side of their staff the score's dynamics stand, from the ones whose staff is certain: under
    a system's last staff (that staff takes them below) or over its first staff (above). Engraving puts dynamics
    under an instrument's staff but above a voice's (its lyrics take the space below), so staves with lyrics on
    the page and staves without are learned apart (kind 'lyric' / 'plain'). Editorial dynamics, in parentheses,
    are left out (often placed apart, above the staff), and a dynamic between two systems counts only when
    clearly nearer one of them. Votes accumulate over the pages in `habits['dyn_votes']`
    {kind: Counter('below'/'above')}; `habits['lyric_staves']`: this page's staves with lyrics."""
    paren = [g for g in mus if g.c == '(' or g.c == '\ue26a']  # (an opening parenthesis: Maestro, SMuFL)
    ys = [(g.y, g.x) for g in mus if g.c in fnt.DYN
          and not any(abs(q.y - g.y) < 0.5 * sp and 0 <= g.x - q.x < 1.5 * sp for q in paren)] \
        + [(t['y'], t['x0']) for t in texts if t['kind'] is None and DYNAMIC_TEXT.match(t['text'].strip())
           and not t['text'].strip().startswith('(')]
    lyric = {id(t['staff']) for t in texts if t['kind'] == 'lyric'}
    habits['lyric_staves'] = lyric
    votes = habits.setdefault('dyn_votes', collections.defaultdict(collections.Counter))
    allst = [st for sys_ in systems for st in sys_]
    for y, x in ys:
        for sys_ in systems:
            first, last = sys_[0], sys_[-1]
            if not first.x0 - sp <= x <= first.x1:
                continue
            for st, side, d in ((last, 'below', y - last.yb), (first, 'above', first.top - y)):
                if not 0 < d < 8 * sp:
                    continue
                # (the nearest other staff, e.g. of the next system, must be clearly farther)
                other = min((max(o.top - y, y - o.yb) for o in allst if o is not st and (o.top > y if side == 'below' else o.yb < y)),
                            default=1e9)
                if d < 0.6 * other:
                    votes['lyric' if id(st) in lyric else 'plain'][side] += 1


def dyn_side(habits, kind):
    """The side ('below'/'above') the score puts the dynamics of a kind of staff, once its votes are clear
    (at least 2, two thirds agreeing), else None."""
    v = habits.get('dyn_votes', {}).get(kind)
    if not v or sum(v.values()) < 2:
        return None
    side, n = v.most_common(1)[0]
    return side if n >= 2 * sum(v.values()) / 3 else None


def lyric_convention(texts, hl, sp, fnt, habits):
    """The profile for this page's lyrics, with its hyphen convention measured: hyphens drawn as short lines
    in the lyric rows (then a '-' typed in a syllable is text, and syllables PyMuPDF merges into one span are
    split at character gaps), or typed as '-' (then every '-' after a letter ends a syllable). On a page
    with neither, the convention found on the earlier pages, else the profile's own setting (its prior)."""
    lyr = [t for t in texts if t['kind'] == 'lyric']
    typed = sum(t['text'].count('-') for t in lyr)
    drawn = sum(1 for x0, x1, y, w in hl if x1 - x0 < 1.5 * sp and any(
        t['y'] - 0.7 * t['size'] < y < t['y'] - 0.05 * t['size'] and t['x0'] - 3 * sp < x0 < t['x1'] + 3 * sp
        for t in lyr))
    if drawn > typed:
        habits['lyrics'] = dict(LYRIC_GAP_SPLIT=0.04, LYRIC_DASH_HYPHEN=False, LYRIC_HYPHEN_SPLIT=False)
    elif typed > drawn:
        habits['lyrics'] = dict(LYRIC_GAP_SPLIT=None, LYRIC_DASH_HYPHEN=True, LYRIC_HYPHEN_SPLIT=True)
    return profile(fnt, **habits['lyrics']) if 'lyrics' in habits else fnt


FIGURE_CHARS = set('0123456789+♯♭♮')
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
                    out.append(dict(font=g.font, size=round(g.size / 2, 1), text=d, x0=g.bbox[0], x1=g.bbox[2],
                                    y=g.y, top=g.y - g.size / 2, flags=0, chars=[(d, g.bbox[0], g.bbox[2])],
                                    kind=None, glyph=g))
    return out


def figured_bass(texts, by_staff, strokes, systems, sp, hsize, fnt, habits):
    """Figured bass under a staff: small upright digits in a text font (one span per digit or per run, "4 3"),
    stacked one text line apart on level rows (fingerings follow the noteheads; figures don't), with the
    music font's accidentals in the same rows, alone (an altered third) or beside a digit, and a short steep
    stroke across a slashed digit. A text style is figures once no word of it under a staff holds a letter and
    its digits stand on such rows, in the upper half of the gap below their staff (a measure number over the
    next staff is no figure); remembered in `habits['figure_style']`, with the top row's depth below the staff
    (`habits['figure_dy']`, sp). Accidentals of a staff without digits (thirds only) are figures when smaller
    than the notes' accidentals, attached to no note, and level with each other (two at least on the page) or at
    that depth. Marks the digits' texts `kind = 'figure'` and takes the figures' accidentals out of `by_staff`.
    Returns {id(staff): [(x, figures)]} by column, figures from the top: (prefix, number, suffix), each None or a
    MusicXML value (number a string)."""
    band = {}
    for sys_ in systems:
        for i, st in enumerate(sys_):
            # (nearer this staff than the next one: a measure number over the next staff is no figure)
            hi = (st.yb + sys_[i + 1].top) / 2 if i + 1 < len(sys_) else st.yb + 8 * sp
            band[id(st)] = (st, st.yb + 1 * sp, hi)

    def staff_over(y):
        return next((st for st, lo, hi in band.values() if lo < y < hi), None)
    styles = collections.defaultdict(list)
    wordy = set()
    for t in texts:
        if t['kind'] is not None or staff_over(t['y']) is None:
            continue
        txt = t['text'].strip()
        if not t['flags'] & 2 and all(c in FIGURE_CHARS or c.isspace() for c in txt):
            styles[(t['font'], t['size'])].append(t)
        elif any(c.isalpha() for c in txt):
            wordy.add((t['font'], t['size']))

    def level_rows(ts, size):
        # per staff: a few rows, stacked about one text line apart
        per = collections.defaultdict(list)
        for t in ts:
            per[id(staff_over(t['y']))].append(t['y'])
        for ys in per.values():
            rows = [sum(r) / len(r) for r in cluster(ys, 0.5 * sp)]
            if len(rows) > 4 or any(not 0.7 * size <= b - a <= 1.7 * size for a, b in zip(rows, rows[1:])):
                return False
        return True
    found = None
    for style, ts in styles.items():
        if style in wordy or not (len(ts) >= 3 or style == habits.get('figure_style')):
            continue
        if level_rows(ts, style[1]) and (found is None or len(ts) > len(styles[found])):
            found = style
    if found is not None:
        habits['figure_style'] = found
    known = found or habits.get('figure_style')
    size = known[1] if known else 2 * sp  # (a text size, for the tolerances)
    # the items of each staff: (x0, x1, y, kind, value); kinds 'digit' (value: the character) and 'acc'
    items = collections.defaultdict(list)
    for t in styles.get(found, ()):
        t['kind'] = 'figure'
        st = staff_over(t['y'])
        for c, x0, x1 in t['chars']:
            if c.strip():
                items[id(st)].append([x0, x1, t['y'], 'digit', c])
    for sid, its in items.items():
        st = band[sid][0]
        habits.setdefault('figure_dy', []).append(round((min(it[2] for it in its) - st.yb) / sp, 2))
    dys = sorted(habits.get('figure_dy', []))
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
    events = sorted([(ch[0].x, ch) for ch in sd['chords']] + [(r['x'], r) for r in sd['rests']
                                                              if not r.get('invisible')], key=lambda e: e[0])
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
        nxt = [e[0] for e in events if e[0] > ex + 0.5 * sp] + [b for b in sd['bars'] if b > ex + 0.5 * sp]
        end = min(nxt) if nxt else None
        figs_ = [(0.0 if i == 0 or end is None or end <= x0 else min(max((x - x0) / (end - x0), 0.0), 0.95), figs)
                 for i, (x, figs) in enumerate(got)]
        if isinstance(ev, dict):
            ev['figures'] = figs_
        else:
            ev[0].figures = figs_


def lyrics_for_staff(st, sd, lt, hl, sp, where, log, fnt=BASE):
    """Syllables of each lyric line under this staff, aligned with the notes in order. Hyphens are short
    horizontal lines between syllables (a trailing '-' in the text also counts)."""
    # rows: syllables at heights within 1.5 pt of the next one up (a chain: a syllable set a little lower than the
    # line's others, Sibelius, joins it even past 1.5 pt from its highest one)
    rows = collections.defaultdict(list)
    key = prev = None
    for t in sorted(lt, key=lambda t: t['y']):
        if prev is None or t['y'] - prev >= 1.5:
            key = t['y']
        rows[key].append(t)
        prev = t['y']
    heads = sorted((ch[0] for ch in sd['chords']), key=lambda h: h.x)
    # rows of one verse: a row beside (not under) the previous one is the same verse, moved up or
    # down by the program (Sibelius: a syllable continued from the previous system)
    verses = []
    for yv in sorted(rows):
        a, b = min(t['x0'] for t in rows[yv]), max(t['x1'] for t in rows[yv])
        if verses and all(b < min(t['x0'] for t in rows[y]) or a > max(t['x1'] for t in rows[y]) for y in verses[-1]):
            verses[-1].append(yv)
        else:
            verses.append([yv])
    for vi, ys in enumerate(verses, 1):
        toks = sorted((t for yv in ys for t in rows[yv]), key=lambda t: t['x0'])
        size = toks[0]['size']
        # (not a speck: the 0.12 pt cap of a tie running off the system's end, Encore)
        hy = [(x0, x1) for x0, x1, y, w in hl if 0.1 * sp < x1 - x0 < 1.5 * sp
              and any(yv - 0.7 * size < y < yv - 0.05 * size for yv in ys)]
        # PyMuPDF may put several syllables in one span: split at spaces and at gaps between characters
        words, fonts_ = [], []  # (fonts_: the font of each word)
        for t in toks:
            cur, prev_x1 = [], None
            # (gaps between characters split only where the program merges syllables into one span,
            # MuseScore; elsewhere glyph boxes may leave small gaps inside words)
            for k, (c, x, xe) in enumerate(t['chars']):
                rest = ''.join(ch[0] for ch in t['chars'][k + 1:]).split(' ')[0]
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
            fonts_ += [t['font']] * (len(words) - len(fonts_))
        joined = []
        for w, font in zip(words, fonts_):
            # a syllable goes on in another font (a phonetic sign its font lacks: "[", "\u0254\u0303", "]"), touching; or an
            # elision sign ties two syllables sung on one note, a sign of its own between them
            if joined:
                pw, pfont = joined[-1]
                gap = w[0][1] - pw[-1][2]
                if (font != pfont and abs(gap) < 0.03 * size) \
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
        # hyphens typed as text (Finale): a token of only '-' between two syllables
        for s_ in [s_ for s_ in syl if set(s_['text']) == {'-'}]:
            i = syl.index(s_)
            if i > 0:
                syl[i - 1]['hy_after'] = True
            elif i + 1 < len(syl):
                syl[i + 1]['hy_before'] = True
            syl.remove(s_)
        # a syllable printed over another one (mostly inside its width, on the same row: a stray character left by
        # the editor, an italic "d" over "Her-") is dropped, with a warning; the line is kept. Not two syllables of
        # comparable widths overlapping (Encore sets "Gon" and "Don", "mem" and "que" of two close notes into each other)
        for s_ in list(syl):
            over = next((o for o in syl if o is not s_ and o["x1"] - o["x0"] > 2 * (s_["x1"] - s_["x0"])
                         and min(o['x1'], s_['x1']) - max(o['x0'], s_['x0']) > 0.5 * (s_['x1'] - s_['x0'])), None)
            if over is not None:
                log(f"{where}: lyric {s_['text']!r} printed over {over['text']!r}: dropped")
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
    # (a line of digits alone is the page number: an edition's page "91" over the composer's line)
    hdr = sorted((t for t in first_page_info if not t['text'].strip().isdigit()), key=lambda t: t['y'])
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
    if right:
        # a lyricist line is not larger than the composer's (larger left texts: part name, movement title)
        leftcol = [t for t in leftcol if t['size'] <= max(b['size'] for b in block) + 0.1]
    if leftcol:
        info['lyricist'] = "\n".join(t['text'].strip() for t in leftcol)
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


def assign_parts(allsys, log):
    """Part index of each staff. Systems may show only some staves (hidden empty staves); the system
    with the most staves defines the parts. A system's staves are found by their labels when they have
    them (the staves of a braced part share its label and are told apart by `staffno`), else by
    content (`match_by_content`). Returns (names, abbreviations): the labels seen for each part."""
    def key(sd, label=None):
        return (sd['label'] if label is None else label, sd.get('staffno', 1))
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
        named = [[k for k in range(n) if sd['label'] and key(sd) in (key(full[k], names[k]), key(full[k], abbrevs[k]))]
                 for sd in sysdata]
        idx = [ks[0] if len(ks) == 1 else None for ks in named]
        # the score's only braced part (a vocal score's piano) is the system's only brace, whatever its clefs
        pairs = [[i for i, f in enumerate(sds) if f.get('staffno', 1) == 2] for sds in (full, sysdata)]
        if len(pairs[0]) == len(pairs[1]) == 1:
            for d in (-1, 0):
                if idx[pairs[1][0] + d] is None:
                    idx[pairs[1][0] + d] = pairs[0][0] + d
        # a label naming a group of parts ("Sopran" for "Sopran 1", "Sopran 2": they sing together) is the
        # first of them, in staff order
        for j, sd in enumerate(sysdata):
            if idx[j] is None and sd['label'] and not named[j]:
                lo = max([k for k in idx[:j] if k is not None], default=-1)
                hi = min([k for k in idx[j + 1:] if k is not None], default=n)
                idx[j] = next((k for k in range(lo + 1, hi) if names[k].startswith(sd['label'] + ' ')
                               and full[k].get('staffno', 1) == sd.get('staffno', 1)), None)
        if None in idx:
            # labels missing or unknown: by clef, range and continuity with the previous system
            idx = profile.match(sysdata, prev, idx, full[0].get('groups', ()), named)
            if idx is None:
                log(f"p{sysdata[0]['page']} s{sysdata[0]['sysno']}: {len(sysdata)} staves instead of {n} "
                    f"that neither labels nor clefs identify; staves taken from the top")
                idx = list(range(len(sysdata)))
            for i, sd in zip(idx, sysdata):
                if sd['label'] and names[i] == f"Part {i + 1}":
                    names[i] = sd['label']  # a label seen only where the full system has none
        for i, sd in zip(idx, sysdata):
            sd['part'] = i
        prev = idx
        profile.add(sysdata)
    abbrevs = [a or nm for a, nm in zip(abbrevs, names)]
    return names, abbrevs


class PartProfile:
    """What is known of each part to recognise its staff in a system without labels: its clef (from the
    system with every staff) and its pitch range (mean and count of the noteheads seen so far)."""

    def __init__(self, full):
        self.clefs = [sd['staff'].clef for sd in full]
        self.staffno = [sd.get('staffno', 1) for sd in full]
        self.sum = [0.0] * len(full)
        self.cnt = [0] * len(full)

    @staticmethod
    def pitches(sd):
        return [common.DIATONIC.index(s) + 7 * o
                for ch in sd['chords'] for h in ch for s, o in [common.note_name(h.clef or sd['staff'].clef, h.steps)]]

    def add(self, sysdata):
        for sd in sysdata:
            ps = self.pitches(sd)
            self.sum[sd['part']] += sum(ps)
            self.cnt[sd['part']] += len(ps)

    def match(self, sysdata, prev, fixed, groups=(), named=None):
        """Best order-preserving choice of parts for the system's staves: clefs must match (and the
        staves whose label is known keep their part); then the staff's mean pitch should be near the
        part's, and the parts of the previous system are preferred. `groups`: the staff groups of the system with
        every staff: staves all in one group are preferably the parts of one group, the one of its name ("Coro I",
        also for "Coro I + II"). `named`: per staff the parts its label names ("S." in both choirs): one of them."""
        n, k = len(self.clefs), len(sysdata)
        whole = next((g for g in sysdata[0].get('groups', ()) if k > 1 and len(g['staves']) == k), None)
        best = None
        for combo in itertools.combinations(range(n), k):
            if any(f is not None and f != c for f, c in zip(fixed, combo)):
                continue
            if named and any(ks and c not in ks for c, ks in zip(combo, named)):
                continue
            if any(f is None and (self.clefs[c] != sd['staff'].clef or self.staffno[c] != sd.get('staffno', 1))
                   for c, sd, f in zip(combo, sysdata, fixed)):
                continue
            # (a label naming several parts, "S." of two choirs, is the first's: one choir alone; their ranges are alike)
            score = -2.0 * sum(c != ks[0] for c, ks in zip(combo, named or ()) if ks)
            for c, sd in zip(combo, sysdata):
                ps = self.pitches(sd)
                if ps and self.cnt[c]:
                    score -= abs(sum(ps) / len(ps) - self.sum[c] / self.cnt[c]) / 3  # in thirds
                if c in prev:
                    score += 1
            # (the staves of one bracket are of one group: not the sopranos of a choir with the basses of the other)
            for g in sysdata[0].get('groups', ()) if groups else ():
                mine = {combo[j] for j in g['staves']}
                if 1 < len(mine) < n and not any(mine <= set(f['staves']) for f in groups):
                    score -= 2 * k
            for g in groups if whole else ():
                if g.get('name') and whole.get('name') and set(combo) <= set(g['staves']):
                    score += k * (2 if g['name'] == whole['name'] else
                                  1 if re.match(re.escape(g['name']) + r'\b', whole['name']) else 0)
            if best is None or score > best[0]:
                best = (score, list(combo))
        return best and best[1]


def full_system(allsys, nparts):
    """A system that shows every staff (not counting staves filled in for hidden ones)."""
    return next((s for s in allsys if len(s) == nparts and not any(sd.get('filler') for sd in s)), None)


def part_groups(allsys, nparts):
    """Staff groups (bracket/square...) of a system with every staff, as part indices (the staves of a
    braced part count as that part), for to_music21(groups=...)."""
    full = full_system(allsys, nparts)
    if not full:
        return []
    return [dict(g, staves=sorted({full[i]['part'] for i in g['staves']})) for g in full[0].get('groups', [])]


def fill_hidden(allsys, nparts):
    """Systems where some staves are hidden (empty): give the missing parts whole-measure rests,
    with the barlines of a visible staff. A part not seen yet takes the clef of its first system."""
    prev, first = {}, {}
    for sysdata in allsys:
        for sd in sysdata:
            first.setdefault(sd['part'], sd['staff'])
    for sysdata in allsys:
        have = {sd['part'] for sd in sysdata}
        for sd in sysdata:
            prev[sd['part']] = sd['staff']
        ref = sysdata[0]
        for p in range(nparts):
            if p in have:
                continue
            old = prev.get(p, first.get(p))
            st = MStaff(ref['staff'].yb, ref['staff'].x0, ref['staff'].x1, ref['staff'].sp)
            st.clef = old.clef if old else 'treble'
            st.key = 0 if st.clef in common.PERCUSSION else ref['staff'].key  # (no key on a percussion staff)
            starts = [st.x0] + ref['bars'][:-1]
            # (no rest after the last barline when the visible staves have nothing there: the space
            # holding a courtesy key or time signature, which build skips)
            last_empty = len(starts) > 1 and not any(
                starts[-1] - 1 <= x for sd in sysdata if 'part' in sd and sd['part'] in have
                for x in [ch[0].x for ch in sd['chords']] + [r['x'] for r in sd['rests']])
            rests = [dict(x=a + 0.5, y=0, dur=F(0), glyph='hidden') for a in (starts[:-1] if last_empty else starts)]
            sysdata.append(dict(ref, part=p, staff=st, chords=[], rests=rests, dyn=[], hairpins=[], words=[],
                                label='', filler=True))
        sysdata.sort(key=lambda sd: sd['part'])


def braced_parts(allsys, nparts):
    """Lists of part indices that are the staves of one braced part (staffno 1, 2...), from a system
    with every staff."""
    full = full_system(allsys, nparts)
    braces = []
    for sd in full or []:
        if sd.get('staffno', 1) == 2:
            braces.append([sd['part'] - 1])
        if sd.get('staffno', 1) > 1:
            braces[-1].append(sd['part'])
    return braces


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


def convert(src, dst, first_page=None, last_page=None, *, fnt):
    """Convert PDF `src` to MusicXML `dst` with the font profile `fnt`. Returns the list of warnings.
    The whole score is always read (time signature, part names and ties come from earlier pages);
    only the measures of the requested pages are written."""
    from . import fonts  # (here: the font modules import this one)
    from .fonts import shapes
    doc = pymupdf.open(src)
    p0, p1 = first_page or 1, last_page or len(doc)
    logs = common.Log()
    allsys = []
    header = None
    habits = {}  # conventions measured on the pages read so far (see parse_page)
    fnts, by_shape = {}, []  # the profile of a page in another music font; such pages and their font's family
    pages, before = {}, {}  # page -> (systems, info, warnings); the habits a page was first read with
    for pn in range(1, len(doc) + 1):
        before[pn] = copy.deepcopy(habits)
        msgs = []
        sy, _, inf = parse_page(doc[pn - 1], pn, msgs.append, habits, fnt=fnt)
        pages[pn] = (sy, inf, msgs)

    def silent():
        return [pn for pn, (sy, _, _) in pages.items()
                if sy and not any(sd['chords'] or sd['rests'] for s_ in sy for sd in s_)]
    # staves without any music on some pages only: pages from another program, their music font not the document's (a
    # document without any music is the caller's: see `read_by_shapes`); a font renumbered by a PDF printer is read by its
    # glyphs' shapes
    empty = silent()
    if empty and any(sy for pn, (sy, _, _) in pages.items() if pn not in empty):
        for pn in empty:
            got = shapes.decode_page(doc, doc[pn - 1])
            if got:
                family, placed = got
                font = fonts.family(family).font
                fnts[pn] = profile(fnt, PLACED={pn - 1: placed},
                                   **{a: getattr(font, a) for a in fonts.generic.FONT_ATTRS if hasattr(font, a)})
                by_shape.append((pn, family))
                msgs = []
                sy, _, inf = parse_page(doc[pn - 1], pn, msgs.append, copy.deepcopy(before[pn]), fnt=fnts[pn])
                pages[pn] = (sy, inf, msgs)
    for family in dict.fromkeys(f for _, f in by_shape):
        logs.append(f"{page_list([pn for pn, f in by_shape if f == family])}: another music font, renumbered by the "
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
    # a page whose lyrics were too sparse to confirm their style (a few syllables under many notes), when a
    # later page confirms that style: read again with it
    for pn, style in sorted(habits.get('lyric_sparse', {}).items()):
        if style == habits.get('lyric_style'):
            h = dict(before[pn], lyric_style=style)
            msgs = []
            sy, _, inf = parse_page(doc[pn - 1], pn, msgs.append, h, fnt=fnts.get(pn, fnt))
            pages[pn] = (sy, inf, msgs)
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
    if not any(m['events'] for ms in parts for m in ms):
        raise common.UnsupportedPDF(f"{src}: staves found but no notes or rests: its music font is not "
                                    f"read (unknown, or re-encoded by the PDF printer)")
    common.fill_unmetered(parts)
    common.measured_symbols(parts)
    single_voice_runs(parts)
    common.carry_over(parts)
    common.voices_by_rhythm(parts)
    fix_ties(parts)
    resolve_open_arcs(parts)
    link_hyphens(parts)
    if (p0, p1) != (1, len(doc)):
        for ms in parts:
            ms[:] = [m for m in ms if p0 <= m['page'] <= p1]
            if ms and not ms[0]['time']:
                ms[0]['time'] = ms[0]['meter']
    info = read_header(header or [], doc[0].rect.width)
    if not info.get('title') and first_music > 1:
        title = title_page(doc, first_music - 1)
        if title:
            info['title'] = title
    sc = to_music21(parts, info.get('title', ''), logs.append, names=names, abbrevs=abbrevs, slurs=True,
                    braces=braces, groups=groups)
    if len(names) == 1 and not any(sd['label'] for sy in allsys for sd in sy):
        # (a single part without a label, an instrumental part: no name, not "Part 1"; warnings still name it so)
        sc.parts[0].partName = sc.parts[0].partAbbreviation = None
    logs.geometry = common.geometry(allsys, parts, names)
    # the self-assessment of each system (see assess_system): not warnings, a side channel
    logs.assessment = [(f"p{sy[0]['page']} s{sy[0]['sysno']}", sy[0]['assessment']) for sy in allsys
                       if 'assessment' in sy[0]]
    sps = sorted(sd['staff'].sp for sy in allsys for sd in sy)
    # page margins from what is kept of the pages with music, all of them (MusicXML's margins hold for every page:
    # the first one may end high, over footnotes; a title page's margins would be those of its text)
    ext = [pages[pn][1]['extent'] for pn in pages if pages[pn][0] and pages[pn][1].get('extent')]
    ext = (min(e[0] for e in ext), min(e[1] for e in ext), max(e[2] for e in ext), max(e[3] for e in ext)) \
        if ext else None
    write_musicxml(sc, dst, info, logs.append, page=page_layout(doc[allsys[0][0]['page'] - 1], sps[len(sps) // 2],
                                                                 ext))
    return logs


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
            for ch in sd['chords']:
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
            st = other['staff']
            for ch in theirs:
                for h in ch:
                    h.home = 1 if host == i else -1
                    h.clef = st.clef_at(ch[0].x)
                guests.append((host, ch, mine))
            out = {id(ch) for ch in theirs}
            other['chords'] = [ch for ch in other['chords'] if id(ch) not in out]
    return guests


def layer_voices(st, sd, sp, log, where):
    """Finale layers: a measure has two voices when a rest is moved off its normal place (above or
    below the staff center) or when an up-stem and a down-stem chord start at the same x. Then voice 1
    = stems up and rests above, voice 2 = stems down and rests below."""
    starts = [st.x0] + sd['bars'][:-1]
    for a, b in zip(starts, sd['bars']):
        chs = [ch for ch in sd['chords'] if a - 1 <= ch[0].x < b - 1]
        rs = [r for r in sd['rests'] if a - 1 <= r['x'] < b - 1]

        def off(r):
            return (r['y'] - st.center) / sp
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
        xs = sorted([r['x'] for r in rs] + [ch[0].x for ch in chs])
        apart = all(q - p > 0.5 * sp for p, q in zip(xs, xs[1:]))

        def in_beam(r):
            return any(c1[0].x < r['x'] < c2[0].x and {id(q) for q in c1[0].beam_rects} & {id(q) for q in c2[0].beam_rects}
                       for c1 in chs for c2 in chs)
        two = any(abs(off(r)) > 1.5 and not (apart and in_beam(r)) for r in rs) or any(together(u, d) for u in ups for d in downs) \
            or any(abs(b[0].x - ch[0].x) < 0.5 * sp for b in bare for ch in ups + downs) \
            or any(abs(c1[0].x - c2[0].x) < 0.5 * sp and c1[0].dur != c2[0].dur
                   for i, c1 in enumerate(chs) for c2 in chs[i + 1:]) \
            or bool(unisons) \
            or any(abs(r["x"] - ch[0].x) < 0.5 * sp for r in rs for ch in chs)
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
            vs = {getattr(ch[0], 'voice', 1) for ch in g if id(ch) in strong}
            if len(vs) == 1:
                v = vs.pop()
                for ch in g:
                    for h in ch:
                        h.voice = v
        for r in rs:
            # two rests at one x are one per voice: the upper one is voice 1 (one above the other,
            # or the same rest printed twice at one place: Capella)
            pair = [r2 for r2 in rs if abs(r2['x'] - r['x']) < 0.5 * sp]
            if len(pair) == 2:
                pair.sort(key=lambda r2: r2['y'])
                r['voice'] = 1 + next(i for i, r2 in enumerate(pair) if r2 is r)
                continue
            # a rest where one voice has a chord is the other voice's; else its height tells
            at = [ch for ch in chs if abs(ch[0].x - r['x']) < 0.5 * sp]
            other = {getattr(ch[0], 'voice', 1) for ch in at}
            same = sorted((ch for ch in chs if ch[0].dur == r['dur']), key=lambda ch: (ch[0].x < r['x'], abs(ch[0].x - r['x'])))
            if len(at) == 1 and not at[0][0].stem:
                # a rest with a stemless note (a whole note) at one x: the upper one is voice 1 (MuseScore: a half
                # rest on its ledger line over a whole note above the staff)
                upper = r['y'] < min(h.y for h in at[0])
                r['voice'] = 1 if upper else 2
                for h in at[0]:
                    h.voice = 2 if upper else 1
            elif len(other) == 1:
                r['voice'] = 3 - other.pop()
            elif abs(off(r)) <= 1.5 and same:
                # at its normal height: with the nearest chord (next one first) of the same value
                r['voice'] = getattr(same[0][0], 'voice', 1)
            else:
                r['voice'] = 2 if off(r) > 0.5 else 1


def measured_verticals(vl, staves, sp, mus, fnt, stem_w, habits):
    """`same_width_verticals` when the page's barlines are as thin as its stems, else None (barlines are
    the lines thicker than stems). Measured on the probable barlines (lines spanning a staff with no
    notehead at either end): on the scores seen, either all of a page's are as thin as its stems (Finale,
    Capella, Finale with Opus fonts) or none are. A page without any keeps the earlier pages' finding."""
    _, bars = same_width_verticals(vl, staves, sp, mus, fnt)
    if not bars:
        return habits.get('verticals')
    thin = sum(1 for v in bars if v[3] <= stem_w + 0.05)
    habits['verticals'] = same_width_verticals if thin > len(bars) / 2 else None
    return habits['verticals']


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
