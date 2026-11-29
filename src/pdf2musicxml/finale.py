"""Finale backend: PDFs printed from Finale (seen: Finale 2019 / v27 through "Microsoft: Print To PDF"),
music font Maestro.

The drawing conventions are close to MuseScore's (stroked staff lines, stems and barlines, filled
beams, filled lens-shaped ties), so this backend runs the MuseScore pipeline with its own glyph table
and a few hooks (see musescore.SMUFL):
- Maestro is a symbol font: its characters come as U+F000 + the font's byte, which is decoded as
  Mac Roman to get the usual Maestro/Sonata characters ('œ' black notehead, '&' treble clef...).
- Stems and barlines are lines of the same width: a barline covers a whole staff and has no notehead
  at either end.
- Two voices on a staff (Finale layers): the first voice has its stems up and its rests above the
  staff center, the second its stems down and its rests below.
"""
import collections
import types
from fractions import Fraction as F

import pymupdf

from . import musescore as ms
from .common import build, fix_ties, to_music21, write_musicxml, page_layout

NOTEHEADS = {'œ': 'black', '˙': 'half', 'w': 'whole', 'W': 'breve'}
RESTS = {'∑': F(4), 'Ó': F(2), 'Œ': F(1), '‰': F(1, 2), '≈': F(1, 4), '®': F(1, 8), 'Ù': F(1, 16)}
ACCID = {'b': -1, 'n': 0, '#': 1, 'Ü': 2, 'º': -2}
CLEFS = {'&': 'treble', 'V': 'treble8', '?': 'bass', 'B': 'c'}
TIME_DIGITS = {str(i): i for i in range(10)}
TIME_SYMBOLS = {'c': (4, 4, 'common'), 'C': (2, 2, 'cut')}
FLAGS = {'j': 1, 'J': 1, 'r': 2, 'R': 2, 'Â': 3, 'Ù': 3}
ARTIC = {'>': 'accent', '.': 'staccato', '-': 'tenuto', '^': 'marcato', 'U': 'fermata', 'u': 'fermata-below',
         ',': 'breath'}
DYN = {'p': 'p', 'f': 'f', 'π': 'pp', 'ƒ': 'ff', 'P': 'mp', 'F': 'mf', 'S': 'sf', 'Z': 'fz', 'm': 'm',
       'z': 'z', 's': 's', 'r': 'r'}
DOT = '.'


def decode(c):
    o = ord(c)
    return bytes([o - 0xF000]).decode('mac_roman') if 0xF000 <= o <= 0xF0FF else c


def verticals(vl, staves, sp, mus):
    """Stems and barlines (same line width in Finale): a barline covers a whole staff and has no
    notehead at either end."""
    heads = [g for g in mus if g.c in NOTEHEADS]
    stems, barls = [], []
    for v in vl:
        x, y0, y1, w = v
        bar = any(st.x0 - 0.5 <= x <= st.x1 + 0.5 and y0 <= st.top + 0.2 * st.sp and y1 >= st.yb - 0.2 * st.sp
                  for st in staves)
        if bar and any((abs(x - g.x) < 0.8 or abs(x - g.bbox[2]) < 0.8)
                       and (abs(g.y - y0) < 0.6 * sp or abs(g.y - y1) < 0.6 * sp) for g in heads):
            bar = False
        if bar:
            barls.append(v)
        elif y1 - y0 > 1.5 * sp:
            stems.append(v)
    return stems, barls


def voices(st, sd, sp, log, where):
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
        two = any(abs(off(r)) > 1.5 for r in rs) or any(abs(u[0].x - d[0].x) < 0.5 * sp for u in ups for d in downs)
        if not two:
            continue
        for col in ms.cluster([ch[0].x for ch in chs], 0.5 * sp):
            at = [ch for ch in chs if col[0] <= ch[0].x <= col[-1]]
            dirs = {ch[0].stem[2] if ch[0].stem else 0 for ch in at}
            if len(at) == 2 and len(dirs) == 1:
                # two chords at one x with their stems the same way: the upper one is voice 1
                at.sort(key=lambda ch: min(h.y for h in ch))
                vs = [1, 2]
            else:
                vs = [(1 if ch[0].stem[2] < 0 else 2) if ch[0].stem else (1 if min(h.y for h in ch) < st.center else 2)
                      for ch in at]
            for ch, v in zip(at, vs):
                for h in ch:
                    h.voice = v
        for r in rs:
            r['voice'] = 2 if off(r) > 0.5 else 1


MAESTRO = types.SimpleNamespace(**dict(
    vars(ms.SMUFL), NOTEHEADS=NOTEHEADS, RESTS=RESTS, ACCID=ACCID, ACC_PAREN='', CLEFS=CLEFS,
    TIME_DIGITS=TIME_DIGITS, TIME_SYMBOLS=TIME_SYMBOLS, FLAGS=FLAGS, DOT=DOT, TUPLET_DIGITS={},
    ARTIC=ARTIC, DYN=DYN, IGNORED=set(' ()'), MET_NOTES={}, MET_DOT='\0', BRACE_GLYPHS='', DYN_EXTRA='() ',
    decode=decode, text_tuplets=False, verticals=verticals, voices=voices,
    # dynamics are placed below their staff by default (about 4 sp under it, as far above the next one)
    dyn_above_bias=0.5,
    # symbols of other fonts (e.g. the system separator) are not text
    text_filter=lambda s: not all(0xF000 <= ord(c) <= 0xF0FF for c in s["text"].strip())))


def detect(doc):
    """True for a PDF from Finale: '.musx'/'.mus' title or Finale creator, and Maestro noteheads."""
    meta = doc.metadata or {}
    named = any('finale' in (meta.get(k) or '').lower() for k in ('creator', 'producer')) \
        or (meta.get('title') or '').lower().endswith(('.musx', '.mus'))
    if not named:
        return False
    for page in list(doc)[:2]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if sum(decode(c["c"]) in NOTEHEADS and ord(c["c"]) >= 0xF000 for c in s["chars"]) >= 1:
                        return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    doc = pymupdf.open(src)
    p0, p1 = first_page or 1, last_page or len(doc)
    logs = []
    allsys = []
    header = []
    for pn in range(1, len(doc) + 1):
        sy, grp, inf = ms.parse_page(doc[pn - 1], pn, logs.append if p0 <= pn <= p1 else (lambda *_: None),
                                     fnt=MAESTRO)
        allsys += sy
        if pn == 1:
            header = inf.get('header', [])
    if not allsys:
        raise ValueError(f"{src}: no staves found")
    names, abbrevs = ms.assign_parts(allsys, logs.append)
    ms.fill_hidden(allsys, len(names))
    # braced parts: consecutive staves numbered 1, 2... in a system with every staff
    full = next(s for s in allsys if len(s) == len(names))
    braces = []
    for sd in full:
        if sd.get('staffno', 1) > 1:
            if sd.get('staffno') == 2:
                braces.append([sd['part'] - 1])
            braces[-1].append(sd['part'])
    groups = ms.part_groups(allsys, len(names))
    parts = build(allsys, logs.append, nparts=len(names))
    fix_ties(parts)
    ms.resolve_open_arcs(parts)
    ms.link_hyphens(parts)
    if (p0, p1) != (1, len(doc)):
        for m_ in parts:
            m_[:] = [m for m in m_ if p0 <= m['page'] <= p1]
            if m_ and not m_[0]['time']:
                m_[0]['time'] = m_[0]['meter']
    info = ms.read_header(header, doc[0].rect.width)
    sc = to_music21(parts, info.get('title', ''), logs.append, None, names=names, abbrevs=abbrevs, slurs=True,
                    braces=braces, groups=groups)
    sps = sorted(sd['staff'].sp for sy in allsys for sd in sy)
    write_musicxml(sc, dst, info, logs.append, page=page_layout(doc[0], sps[len(sps) // 2]))
    return logs
