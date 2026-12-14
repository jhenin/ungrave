"""The marks that order the playing: the segno and coda signs, "To Coda", "Fine", "D.S. al Coda", "D.C. al Fine"... (repeat
barlines are read with the staff, `staff.repeat_barlines`, endings with the texts, `texts.read_voltas`).

Found on the page before its other texts are sorted (`find_jumps`: "D.C. al Fine" under a system is no lyrics), placed at the
start or the end of a measure by `common.build` (`place`), and understood over the whole score (`resolve`): which of the
coda signs is the one to leave from."""
import re

from .model import Jump

SEGNO, CODA = '\U0001d10b', '\U0001d10c'  # how the two signs stand in the texts read here: Unicode's
# the signs as a text font draws them: SMuFL's (its variants too; a music font's are in the glyph tables)
SIGNS = {'': SEGNO, '': SEGNO, '': SEGNO, SEGNO: SEGNO, '': CODA, '': CODA, CODA: CODA}

_OPEN = r'^[\s(\[]*'
DA_CAPO = re.compile(_OPEN + r'(?:D\. ?C\b\.?(?![A-Z])|DC\b|[Dd]a ?[Cc]apo\b|DA CAPO\b)')
DAL_SEGNO = re.compile(_OPEN + r'(?:D\. ?S\b\.?(?![A-Z])|DS\b|[Dd]al ?[Ss]egno\b|DAL SEGNO\b|[Dd]al ' + SEGNO + ')')
# "To Coda", "To (sign)", "al Coda" by itself ("D.S. al Coda" is the jump to the segno)
TO_CODA = re.compile(_OPEN + rf'(?:go )?(?:to|al|alla)(?: the)?(?:[\s(\[]+coda\b|[\s(\[]*{CODA})+[\s.)\]]*$', re.I)
FINE = re.compile(_OPEN + r'(?:Fine|FINE)[\s.)\]]*$')
THE_CODA = re.compile(rf'^\s*(?:coda\s*)?{CODA}\s*(?:coda)?[\s.:]*$', re.I)
THE_SEGNO = re.compile(rf'^\s*{SEGNO}\s*$')
CODA_WORD = re.compile(r'^\s*coda[\s.:]*$', re.I)
# what may follow "D.C." or "D.S." (not "D. S. Bach")
TAIL = re.compile(rf'^(?:[\s.,()\[\]{SEGNO}{CODA}]|\b(?:al|alla|la|il|fine|segno|coda|capo|e|ed|poi|and|then|to|the|sign|'
                  r'senza|con|with|without|no|sans|rep|repeats?|repetition|repetizione|ripetizione|replica|reprises?)\b)*$', re.I)
# a coda sign no such word leads to: not the jump's, but that of the measure after it ("D.C." | (sign))
LOOSE_CODA = re.compile(rf'(?<![\s(])(?<!\bal)(?<!\balla)(?<!\bla)(?<!\bto)(?<!\bthe)(?<!\bcoda)[\s(]+{CODA}', re.I)


def jump_kind(text):
    """What a text with its signs (`SEGNO`, `CODA`) is: 'dacapo', 'dalsegno', 'tocoda', 'coda', 'segno', 'fine' or None."""
    text = ' '.join(text.split())
    return next((k for k, r in (('dacapo', DA_CAPO), ('dalsegno', DAL_SEGNO), ('tocoda', TO_CODA), ('coda', THE_CODA),
                                ('segno', THE_SEGNO), ('fine', FINE)) if r.search(text)), None)


def goes_on(text):
    """Whether several texts and signs in a row are one "D.C." or "D.S." with what it says."""
    tail = DAL_SEGNO.sub('', DA_CAPO.sub('', text, count=1), count=1)
    return bool(TAIL.match(tail)) and not LOOSE_CODA.search(text)


def printed_words(text):
    """The words of a mark, a sign as its name where a word leads to it ("To (sign)": "To Coda"), else left out ("D.S. (sign)
    al Coda", "To Coda (sign)")."""
    for sign, name in ((CODA, 'Coda'), (SEGNO, 'Segno')):
        text = re.sub(rf'\b(al|alla|dal|to|la|the)([\s(]*){sign}', rf'\1\2 {name} ', text, flags=re.I).replace(sign, ' ')
    return re.sub(r'([(\[]) |\s*[(\[]\s*[)\]]', r'\1', re.sub(r'\s+([.,)\]])', r'\1', ' '.join(text.split())))


def find_jumps(L, fine=False):
    """Adds the marks of a page to `L.jumps`; their texts are of the kind 'jump' from then on. `fine`: "Fine" alone, once the
    lyrics are known (it is a word too); else all the others."""
    P, fnt = L.P, L.fnt
    items = []  # [(x0, x1, baseline, size, text with its signs, the Text or None)]
    for t in P.texts:
        if t.kind is None and not t.upwards and t.text.strip():
            items.append((t.x0, t.x1, t.y, t.size, ''.join(SIGNS.get(c, c) for c in t.text), t))
    for g in P.symbols:
        # (a symbol of the music font)
        sign = SEGNO if g.c and g.c in fnt.SEGNO else CODA if g.c and g.c in fnt.CODA else None
        if sign and not fine:
            items.append((g.bbox[0], g.bbox[2], g.y, g.size, sign, None))
    items.sort(key=lambda i: i[0])
    taken = set()
    for first in items:
        if id(first) in taken:
            continue
        # the texts and signs running on from it on its line: "D.S.", the sign, "al Coda"
        run = [first]
        while not fine and len(run) < 8:
            x1, y, size = run[-1][1], first[2], max(i[3] for i in run if i[5] or len(run) == 1)
            nxt = next((i for i in items if i not in run and id(i) not in taken and -0.3 * size < i[0] - x1 < 1.2 * size
                        and i[0] > run[-1][0] and abs(i[2] - y) < 0.8 * size), None)
            if nxt is None:
                break
            run.append(nxt)
        for n in range(len(run), 0, -1):
            text = ' '.join(i[4] for i in run[:n])
            kind = jump_kind(text)
            if kind and (kind == 'fine') == fine and (kind not in ('dacapo', 'dalsegno') or goes_on(text)):
                run = run[:n]
                break
        else:
            continue
        x0, x1, y = run[0][0], run[-1][1], first[2]
        st = L.staff_of(y)
        if st.dist(y) > 10 * st.sp:
            continue  # (a title, a footer)
        taken |= {id(i) for i in run}
        for i in run:
            if i[5]:
                i[5].kind = 'jump'
        words = printed_words(text) if kind not in ('segno', 'coda') else None
        L.jumps.append(Jump(kind, words, x0, x1, y, st, 'above' if y < st.center else 'below'))
    # the coda sign printed over or under "To Coda" is that mark's
    for j in [j for j in L.jumps if j.kind == 'tocoda' and j.text]:
        L.jumps = [k for k in L.jumps if not (k.kind == 'coda' and k.staff is j.staff and abs(k.y - j.y) < 4 * j.staff.sp
                                              and k.x0 < j.x1 and k.x1 > j.x0)]


def place(jump, starts, ends, sp):
    """The measures of a system a mark may belong to, as [(index, 'start' | 'end')], the measures given by the x of their
    ends. A sign to play from stands at the start of its measure, over the barline or a little before it; a mark to leave
    at, at the end: over the barline it reaches or starts at, else in its measure. A coda sign may be either (`resolve`)."""
    last = len(ends) - 1

    def at_start(x):
        return next((i for i, b in enumerate(ends) if x < b - 2.5 * sp), last)

    def at_end(x0, x1):
        over = [i for i, b in enumerate(ends) if x0 - sp <= b <= x1 + sp]
        if over:
            return min(over, key=lambda i: abs(ends[i] - x1))
        return next((i for i, b in enumerate(ends) if x1 < b), last)
    mid = (jump.x0 + jump.x1) / 2
    if jump.kind == 'segno':
        return [(at_start(mid), 'start')]
    if jump.kind == 'coda':
        return [(at_start(mid), 'start'), (at_end(mid - 2 * sp, mid + 2 * sp), 'end')]
    return [(at_end(jump.x0, jump.x1), 'end')]


def resolve(parts):
    """The marks of a score, from those its measures may have: [(measure number, 'start' | 'end', Jump, name)], `name` the one
    tying a jump to where it goes ('segno', 'coda', then 'segno2'...).

    Two coda signs without "To Coda" are the usual engraving: the player leaves at the first, before the D.S. or D.C., for the
    second, after it. A text "Coda" without a sign is where the coda starts only if something leads to it (else it is a
    title)."""
    found = {}  # {id(Jump): (Jump, {side: measure number})}
    for ms in parts[:1]:
        for mn, m in enumerate(ms, 1):
            for j, side in m.jumps:
                found.setdefault(id(j), (j, {}))[1][side] = mn
    out = []  # [[measure number, side, Jump, kind]]
    for j, at in found.values():
        if j.kind == 'coda' and 'start' not in at:
            continue  # (of a page not converted)
        side = 'start' if j.kind in ('segno', 'coda') else 'end'
        if not any(o[2].kind == j.kind and o[0] == at[side] for o in out):  # (printed over several staves)
            out.append([at[side], side, j, j.kind])

    def order():
        out.sort(key=lambda o: (o[0], o[1] == 'end'))
    order()
    to_coda = any(o[3] == 'tocoda' or o[3] in ('dacapo', 'dalsegno') and 'coda' in o[2].text.lower() for o in out)
    if to_coda:
        for mn in range(1, max(map(len, parts)) + 1):
            for ms in parts:
                for w in [w for w in ms[mn - 1].words if CODA_WORD.match(w[1] or '')] if mn <= len(ms) else ():
                    ms[mn - 1].words.remove(w)
                    if not any(o[3] == 'coda' and o[0] == mn for o in out):
                        out.append([mn, 'start', Jump('coda', w[1].strip(), w[0], w[0], 0, None, 'above'), 'coda'])
        order()
    # the coda signs between two jumps back: the first after a jump is where the one left from before it lands
    groups = [[]]
    for o in out:
        if o[3] in ('dacapo', 'dalsegno'):
            groups.append([])
        elif o[3] in ('coda', 'tocoda'):
            groups[-1].append(o)
    landing = False
    for here, after in zip(groups, groups[1:] + [[]]):
        here = here[1:] if landing else here
        landing = bool(here) and any(o[3] == 'coda' for o in after)
        for o in here if landing else ():
            at = found.get(id(o[2]), (None, {}))[1]
            if o[3] == 'coda' and not o[2].text and 'end' in at:
                o[:] = [at['end'], 'end', o[2], 'tocoda']
    order()
    # names: a D.S. goes to the last segno before it, "To Coda" to the next coda
    marks = []
    for n, (mn, side, j, kind) in enumerate(out):
        goal = {'dalsegno': 'segno', 'tocoda': 'coda'}.get(kind, kind)
        before = sum(1 for o in out[:n] if o[3] == goal)
        k = max(before, 1) if kind == 'dalsegno' else before + 1
        if kind == 'tocoda' and before and not any(o[3] == 'coda' for o in out[n:]):
            k = before  # (no coda follows)
        marks.append((mn, side, j, kind, goal if k == 1 else f'{goal}{k}'))
    return marks
