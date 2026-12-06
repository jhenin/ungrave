"""Which glyph-table entries the test scores use, and what a candidate PDF would add.

    python scripts/coverage.py                 # every table entry no test PDF uses, by family
    python scripts/coverage.py --probe X.pdf   # what X.pdf adds to the test PDFs (decide before keeping it)

The test PDFs are `tests/*.pdf` and `tests/private/*.pdf` (proof PDFs left out). Each is surveyed once
(`glyphs.survey`: the characters of its music fonts with the role the tables give them) and summarised in a cache
(`$XDG_CACHE_HOME/ungrave/coverage.json`), redone when the PDF or a table file changes.

An entry is used when a PDF read with its family (or a family that `extends` it) sets its character; an
Emmentaler `[names]` entry when a PDF names a glyph so; an Opus `[special]` byte when an OpusSpecial font sets it.
Unused entries are the gaps: they were taken from other projects' data (marked in the files: (F), copyist) or
guessed, and wait for a score that uses them. Read-only: writes nothing but the cache.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault('UNGRAVE_DATA', '')  # the packaged tables only, as the tests read them

import pymupdf  # noqa: E402

from ungrave import glyphs  # noqa: E402
from ungrave.fonts import tables  # noqa: E402

DATA = ROOT / "src/ungrave/fonts/data"
CACHE = pathlib.Path(os.environ.get('XDG_CACHE_HOME', pathlib.Path.home() / '.cache')) / 'ungrave/coverage.json'
# font names that point at a gap (families or programs no test score has yet)
WATCH = re.compile(r'engraver|jazz|broadway|copyist|petrucci|mscore|helsinki|inkpen|reprise|doremi|sonata|'
                   r'tamburo|seville|ash|kousaku|capella|emmentaler|feta|gonville|petaluma|bravura|leland|edwin',
                   re.I)


def corpus():
    return sorted(p for p in list((ROOT / 'tests').glob('*.pdf')) + list((ROOT / 'tests/private').glob('*.pdf'))
                  + list((ROOT / 'tests/generated/out').glob('*.pdf'))
                  if not p.name.endswith('.proof.pdf'))


def tables_stamp():
    h = hashlib.sha1()
    for p in sorted(DATA.glob('*.toml')):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def summary(pdf):
    """What `pdf` holds, as far as coverage goes (a dict that JSON keeps)."""
    meta = pymupdf.open(str(pdf)).metadata or {}
    out = {'creator': meta.get('creator') or '', 'producer': meta.get('producer') or '', 'family': None,
           'backend': None, 'fonts': [], 'used': [], 'names': [], 'special': [], 'unknown': []}
    try:
        sv = glyphs.survey(pdf)
    except Exception as e:  # (a PDF no backend reads: its fonts still say something)
        out['error'] = f'{type(e).__name__}: {e}'
        doc = pymupdf.open(str(pdf))
        out['fonts'] = [[f, '?'] for f in sorted({f[3].split('+')[-1] for p in doc for f in p.get_fonts()})]
        return out
    out['backend'] = sv.backend
    out['family'] = pathlib.Path(sv.file).stem if sv.file and sv.file.endswith('.toml') else None
    used, names, special, unknown = set(), set(), set(), []
    for f in sv.fonts.values():
        out['fonts'].append([f.name, f.usage])
        for ch in f.chars.values():
            if ch.name:
                names.add(ch.name)
            if 'special' in f.name.lower() and len(ch.raw) == 1:
                o = ord(ch.raw)
                special.add(f'0x{(o - 0xF000 if 0xF000 <= o <= 0xF0FF else o):02X}')
            if f.usage != 'music':
                continue
            if ch.role is not None:
                used.add((ch.decoded, ch.role[0], json.dumps(ch.role[1], ensure_ascii=False, default=str)))
            else:
                unknown.append([f.name, ch.decoded, ch.count])
    out['used'] = sorted(used)
    out['names'] = sorted(names)
    out['special'] = sorted(special)
    out['unknown'] = sorted(unknown, key=lambda u: -u[2])
    return out


def load_cache():
    try:
        return json.loads(CACHE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def summaries(pdfs, quiet=False):
    """{path: summary} of the PDFs, from the cache where still valid."""
    cache, stamp, changed = load_cache(), tables_stamp(), False
    out = {}
    for p in pdfs:
        st = p.stat()
        key, sig = str(p.resolve()), [st.st_mtime, st.st_size, stamp]
        hit = cache.get(key)
        if hit is None or hit.get('sig') != sig:
            if not quiet:
                print(f'surveying {p.name}...', file=sys.stderr)
            hit = cache[key] = {'sig': sig, 'summary': summary(p)}
            changed = True
        out[key] = hit['summary']
    if changed:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
    return out


def entries(family):
    """[(section, key, comment)] of a family's own file, in file order (sections giving characters a meaning,
    [names], [special])."""
    out, sec = [], None
    for line in (DATA / f'{family}.toml').read_text(encoding='utf-8').splitlines():
        m = re.match(r'^\[(\w+)\]', line)
        if m:
            sec = m.group(1)
            continue
        m = re.match(r'^\s*"((?:[^"\\]|\\.)*)"\s*=\s*[^#]*(#.*)?$', line)
        if m and sec and (sec in tables.ROLES or sec in ('symbol', 'names', 'special')):
            key = m.group(1).replace('\\"', '"').replace('\\\\', '\\')
            out.append((sec, key, (m.group(2) or '').lstrip('# ').strip()))
    return out


def families_of(s):
    """The families whose entries a summary's characters count for: its own and those it extends."""
    fam = s.get('family')
    return [fam] + list(tables.ancestors(fam)) if fam else []


def usage(sums):
    """{family: {'chars': set, 'names': set, 'special': set}} over the summaries."""
    out = {}
    for s in sums.values():
        lily = s.get('backend') == 'lilypond'
        for fam in families_of(s) + (['emmentaler'] if lily else []):
            u = out.setdefault(fam, {'chars': set(), 'names': set(), 'special': set()})
            u['chars'] |= {d for d, _, _ in s['used']}
            u['names'] |= set(s['names'])
            u['special'] |= set(s['special'])
    return out


def is_used(u, sec, key):
    if u is None:
        return False
    if sec == 'names':
        return key in u['names']
    if sec == 'special':
        return key.upper().replace('0X', '0x') in u['special']
    return tables.char(key) in u['chars']


def report(sums):
    u = usage(sums)
    progs = {}
    for s in sums.values():
        progs.setdefault(s.get('family') or '(none)', set()).add((s['creator'] or '-') + ' / ' + (s['producer'] or '-'))
    for p in sorted(DATA.glob('*.toml')):
        fam = p.stem
        es = entries(fam)
        unused = [e for e in es if not is_used(u.get(fam), e[0], e[1])]
        print(f'== {fam}: {len(es) - len(unused)} of {len(es)} entries used by a test PDF')
        for prog in sorted(progs.get(fam, ())):
            print(f'   seen: {prog}')
        for sec, key, comment in unused:
            print(f'   unused [{sec}] {key!r}' + (f'  # {comment}' if comment else ''))


def probe(pdfs):
    base = summaries(corpus(), quiet=True)
    u = usage(base)
    known_fonts = {f for s in base.values() for f, _ in s['fonts']}
    known_progs = {(s['creator'], s['producer']) for s in base.values()}
    for p in pdfs:
        p = pathlib.Path(p)
        s = summary(p)
        adds = []
        print(f'== {p.name}')
        print(f'   creator {s["creator"]!r}, producer {s["producer"]!r}; backend {s["backend"]}, family {s["family"]}'
              + (f'; {s["error"]}' if 'error' in s else ''))
        if (s['creator'], s['producer']) not in known_progs:
            adds.append('a new creator/producer')
        for f, usage_ in s['fonts']:
            if f not in known_fonts and (usage_ == 'music' or WATCH.search(f)):
                adds.append(f'font {f} ({usage_})')
        for fam in families_of(s):
            new = sorted({(d, r, v) for d, r, v in s['used'] if not is_used(u.get(fam), r, d)}
                         & {(d, r, v) for d, r, v in s['used']
                            if any(tables.char(k) == d for _, k, _ in entries(fam))})
            if new:
                adds.append(f'{fam} entries no test score uses: '
                            + ', '.join(f'{d!r} {r}={json.loads(v)}' for d, r, v in new))
        if s.get('backend') == 'lilypond':
            new = sorted(set(s['names']) - u.get('emmentaler', {}).get('names', set()))
            if new:
                adds.append('LilyPond glyph names no test score has: ' + ', '.join(new))
        if s['unknown']:
            adds.append('unknown glyphs: ' + ', '.join(f'{d!r} x{n} ({f})' for f, d, n in s['unknown'][:12]))
        print('   adds: ' + ('\n         '.join(adds) if adds else 'nothing'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--probe', nargs='+', metavar='PDF', help='what these PDFs would add to the test PDFs')
    a = ap.parse_args(argv)
    if a.probe:
        probe(a.probe)
    else:
        report(summaries(corpus()))


if __name__ == '__main__':
    main()
