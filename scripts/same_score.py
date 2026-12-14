#!/usr/bin/env python3
"""Do two MusicXML files say the same? Every element is placed in time (part, measure, staff, voice, quarters from the
measure's start) and compared with what it holds, whatever the order in the file, the divisions, the ids and the numbers of
the voices, slurs and wedges:

    .venv/bin/python scripts/same_score.py a.musicxml b.musicxml
    .venv/bin/python scripts/same_score.py tests/regress/base tests/regress/new    every file of a folder

Not compared: the encoding's program and date, layout attributes without a meaning of their own (IGNORED_ATTRS), hidden
rests and <forward>, which only fill a voice's time. --no-accidentals leaves out the printed accidentals. The exit status is
1 when a file differs."""
import argparse
import collections
import pathlib
import sys
from fractions import Fraction as F
from xml.etree import ElementTree as ET

# positions and defaults spelled out: (tag or None for any, attribute)
IGNORED_ATTRS = {(None, 'default-x'), (None, 'default-y'), (None, 'id'), (None, '{http://www.w3.org/XML/1998/namespace}space'),
                 ('rehearsal', 'halign'), ('rehearsal', 'valign'), ('lyric', 'name'), ('notehead', 'parentheses'),
                 ('page-margins', 'type'), ('metronome', 'parentheses')}
NUMBERED = ('slur', 'wedge', 'dashes', 'tuplet')  # their number only tells apart those open at a time


def text_of(el, skip=()):
    """An element as a text, its children in alphabetical order when theirs has no meaning (notations)."""
    attrs = {k: v for k, v in el.attrib.items() if (None, k) not in IGNORED_ATTRS and (el.tag, k) not in IGNORED_ATTRS
             and not (k == 'number' and el.tag in NUMBERED)}
    kids = [text_of(c, skip) for c in el if c.tag not in skip
            and not (c.tag == 'alter' and c.text == '0')]
    if el.tag in ('notations', 'articulations', 'technical', 'ornaments'):
        kids.sort()
    return f"{el.tag}{''.join(f' {k}={v}' for k, v in sorted(attrs.items()))}({(el.text or '').strip()}{' '.join(kids)})"


def place(part, skip):
    """Counter of (measure index, staff, voice, time, what) of a part; ties of spans: start and stop places."""
    out = collections.Counter()
    divisions = 1
    open_, spans_ = {}, []
    for i, m in enumerate(part.findall('measure'), 1):
        out[i, 'measure', m.get('number'), m.get('implicit', 'no')] += 1
        now = start = F(0)
        voices = {}  # (staff, voice) -> its rank
        for el in m:
            t = now
            staff = el.findtext('staff', '1')
            if el.tag == 'attributes':
                if el.find('divisions') is not None:
                    divisions = int(el.findtext('divisions'))
                for c in el:
                    if c.tag != 'divisions':
                        out[i, float(now), text_of(c)] += 1
            elif el.tag in ('backup', 'forward'):
                d = F(int(el.findtext('duration')), divisions)
                now += d if el.tag == 'forward' else -d
            elif el.tag == 'note':
                d = F(el.findtext('duration', '0')) / divisions
                if el.find('chord') is not None:
                    t = start
                else:
                    start, now = now, now + d
                if el.get('print-object') == 'no' and el.find('rest') is not None:
                    continue
                # (a voice's number: its rank among those of the measure, in the order of the numbers)
                voice = int(el.findtext('voice', '1'))
                voices.setdefault(voice, None)
                out[i, staff, ('voice', voice), round(float(t), 3), round(float(d), 3),
                    text_of(el, skip | {'duration', 'staff', 'voice', 'instrument'})] += 1
                for c in el.iter('slur'):
                    _span(open_, spans_, c, (i, staff, round(float(t), 3)))
            elif el.tag == 'direction':
                t += F(el.findtext('offset', '0')) / divisions
                out[i, staff, round(float(t), 3), text_of(el, {'offset', 'staff'})] += 1
                for c in el.iter():
                    if c.tag in ('wedge', 'dashes'):
                        _span(open_, spans_, c, (i, staff, round(float(t), 3)))
            elif el.tag == 'figured-bass':
                d = el.findtext('duration')
                out[i, staff, round(float(t), 3), d and round(float(F(d) / divisions), 3), text_of(el, {'duration'})] += 1
            elif el.tag == 'barline':
                kids = ' '.join(sorted(text_of(c) for c in el))
                out[i, 'barline', el.get('location'), kids] += 1
            else:
                out[i, text_of(el)] += 1
        rank = {v: k for k, v in enumerate(sorted(voices), 1)}
        for key in [k for k in out if k[0] == i and len(k) == 6]:
            out[key[:2] + (rank[key[2][1]],) + key[3:]] += out.pop(key)
    for kind, a, b in spans_:
        out[a[0], 'span', kind, a, b] += 1
    for (kind, _), v in open_.items():
        for a in v.values():
            out[a[0], 'OPEN SPAN', kind, a] += 1
    return out


def _span(open_, spans_, el, where):
    """Pairs the ends of one number, in the order of the file (an end may be written before its start)."""
    key = (el.tag, el.get('number', '1'))
    ends = open_.setdefault(key, {})
    side, other = ('stop', 'start') if el.get('type') == 'stop' else ('start', 'stop')
    if other in ends:
        a = ends.pop(other)
        spans_.append((el.tag, a, where) if side == 'stop' else (el.tag, where, a))
    else:
        ends[side] = where


def head(root, skip):
    """What the file says outside the measures."""
    out = collections.Counter()
    for el in root:
        if el.tag in ('part', 'identification', 'part-list'):
            continue
        out[text_of(el)] += 1
    for el in root.iterfind('identification/creator'):
        if el.text != 'Music21':  # (music21's own name for a composer it doesn't know)
            out[text_of(el)] += 1
    group = {}
    for i, el in enumerate(root.iterfind('part-list/*')):
        if el.tag == 'score-part':
            out['part', sum(1 for e in list(root.find('part-list'))[:i] if e.tag == 'score-part'), text_of(el)] += 1
        else:
            at = sum(1 for e in list(root.find('part-list'))[:i] if e.tag == 'score-part')
            if el.get('type') == 'start':
                group[el.get('number')] = (at, ' '.join(text_of(c) for c in el))
            else:
                a, what = group.pop(el.get('number'))
                out['group', a, at - 1, what] += 1
    return out


def differences(a, b, accidentals=True):
    """[text] of what only one of the two files has."""
    ra, rb = ET.parse(a).getroot(), ET.parse(b).getroot()
    skip = set() if accidentals else {'accidental'}
    pairs = [('header', head(ra, skip), head(rb, skip))]
    pa, pb = ra.findall('part'), rb.findall('part')
    if len(pa) != len(pb):
        return [f'{len(pa)} parts against {len(pb)}']
    pairs += [(f'part {i}', place(x, skip), place(y, skip)) for i, (x, y) in enumerate(zip(pa, pb), 1)]
    out = []
    for name, x, y in pairs:
        both = [(k, '-') for k in (x - y).elements()] + [(k, '+') for k in (y - x).elements()]
        out += [f'{sign} {name}: {k}' for k, sign in sorted(both, key=lambda t: (t[0][0] if isinstance(t[0][0], int) else 0,
                                                                                 str(t[0]), t[1]))]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('a')
    ap.add_argument('b')
    ap.add_argument('--no-accidentals', action='store_true', help="don't compare the printed accidentals")
    ap.add_argument('-n', type=int, default=12, help="differences shown per file")
    args = ap.parse_args()
    a, b = pathlib.Path(args.a), pathlib.Path(args.b)
    files = [(a, b)] if a.is_file() else [(a / n, b / n) for n in sorted({p.name for d in (a, b) for p in
                                                                         d.glob('*.musicxml')})]
    bad = 0
    for x, y in files:
        diff = ['missing: ' + str(p) for p in (x, y) if not p.exists()] or differences(x, y, not args.no_accidentals)
        if diff:
            bad += 1
            print(f'{x.stem}: {len(diff)} differences')
            for line in diff[:args.n]:
                print('   ', line[:400])
    print(f'{len(files)} files, {bad} differ')
    return bool(bad)


if __name__ == '__main__':
    sys.exit(main())
