"""The user's glyph data kept tidy: what ungrave's own data now holds alike is taken out of the user's files.

The user's folder (`tables.USER`) gathers the wizard's answers (`<family>.toml`, merged over the packaged file by
`tables.overlay`) and the shapes learned after each conversion (`<family>.shapes.json`). Once the packaged data holds
an entry too, the user's copy only hides later fixes of it (a user entry always wins): `tidy_if_changed` removes such
copies, once after each change of the packaged data (a fingerprint of it is kept in the user's folder, `.packaged`).
Nothing is lost: only entries meaning exactly what the packaged data alone means are removed. A user entry differing
from the packaged one is an override, and stays.
"""
import contextlib
import hashlib
import json
import logging
import pathlib
import re

from . import shapes, tables

log = logging.getLogger(__name__)

STAMP = '.packaged'  # (in the user's folder: the fingerprint of the packaged data last tidied against)


@contextlib.contextmanager
def packaged_only():
    """The tables and the shapes library as ungrave ships them, the user's data left out."""
    saved = tables.USER
    tables.USER = None
    tables.clear()
    try:
        yield
    finally:
        tables.USER = saved
        tables.clear()


def fingerprint():
    """A digest of the packaged data files (tables and shapes)."""
    h = hashlib.sha1()
    files = {p.name: p for folder in (tables.DATA, shapes.PACKAGED) for p in pathlib.Path(folder).glob('*')
             if p.suffix in ('.toml', '.json') and p.is_file()}
    for name in sorted(files):
        h.update(name.encode() + b'\0' + files[name].read_bytes() + b'\0')
    return h.hexdigest()


def _user_toml(path):
    try:
        return tables._load_file(path)
    except (OSError, ValueError) as e:
        log.warning('%s not read: %s', path, e)
        return None


def _packaged_base(family, mine):
    """The packaged meaning of the family's characters (`tables.raw`, through `extends`), for a user's file `mine`:
    the packaged family's, or for a family of the user's own, the packaged family it extends; None if neither."""
    if tables.path(family).exists():
        return tables.raw(family)
    parent = mine.get('extends')
    return tables.raw(parent) if parent and tables.path(parent).exists() else None


def _meanings(d, k):
    """The (section, value) pairs a merged table dict gives character key `k`."""
    out = {(sec, json.dumps(v[k], sort_keys=True)) for sec, v in d.items()
           if (sec in tables.ROLES or sec == 'symbol') and isinstance(v, dict) and k in v}
    if k in d.get('blank', {}).get('chars', []):
        out.add(('blank', None))
    return out


def redundant(family, mine):
    """The entries of the user's file `mine` (its dict) for `family` that the packaged data gives alike:
    [(section, key)], section 'names' for glyph names. Call under `packaged_only`. An entry counts only when it is
    the character's single meaning there: a user entry also takes the character out of the packaged file's other
    sections (`tables.overlay`), so one with a second packaged meaning is not a copy."""
    base = _packaged_base(family, mine)
    if base is None:
        return []
    out = []
    for sec, v in mine.items():
        if not isinstance(v, dict):
            continue
        if sec in tables.ROLES or sec == 'symbol':
            for k, w in v.items():
                own_ = {(s, j) for s, j in _meanings(mine, k)}
                if _meanings(base, k) == {(sec, json.dumps(w, sort_keys=True))} and len(own_) == 1:
                    out.append((sec, k))
        elif sec == 'blank':
            for k in v.get('chars', []):
                if _meanings(base, k) == {('blank', None)} and len(_meanings(mine, k)) == 1:
                    out.append((sec, k))
        elif sec == 'names':
            known = base.get('names', {})
            out += [(sec, k) for k, w in v.items() if known.get(k) == w]
    return out


def _drop(text, sec, k):
    """The file's text without entry `k` of section [sec] (its line; for [blank], its place in the chars list)."""
    from .. import glyphs
    if sec == 'blank':
        return glyphs._drop_entry(text, tables.char(k), 'blank', None)
    span = glyphs._section_span(text, sec)
    if not span:
        return text
    pat = re.compile(r'^' + re.escape(json.dumps(k, ensure_ascii=False)) + r' = .*\n?', re.M)
    return text[:span[0]] + pat.sub('', text[span[0]:span[1]], count=1) + text[span[1]:]


def _drop_empty_sections(text):
    """The text without the headers of sections left empty (an empty [blank] chars list too)."""
    from .. import glyphs
    d = glyphs._toml().loads(text)
    for sec, v in d.items():
        if isinstance(v, dict) and (not v or (sec == 'blank' and set(v) == {'chars'} and not v['chars'])):
            if sec == 'blank':
                text = re.sub(r'^chars = \[\]\n?', '', text, flags=re.M)
            text = re.sub(r'^\[' + re.escape(sec) + r'\][^\n]*\n?', '', text, count=1, flags=re.M)
    return re.sub(r'\n{3,}', '\n\n', text)


def _has_entries(d):
    return any(isinstance(v, dict) and v and not (sec == 'blank' and not v.get('chars')) for sec, v in d.items()
               if sec != 'font') or 'font' in d


def tidy_tables(folder):
    """Remove from the user's table files in `folder` the entries the packaged data gives alike; a file left without
    entries goes. Returns what was removed, one line each."""
    from .. import glyphs
    done = []
    for path in sorted(pathlib.Path(folder).glob('*.toml')):
        mine = _user_toml(path)
        if not mine:
            continue
        with packaged_only():
            drop = redundant(path.stem, mine)
        if not drop:
            continue
        text = path.read_text(encoding='utf-8')
        for sec, k in drop:
            text = _drop(text, sec, k)
            done.append(f'{path.name} [{sec}] {json.dumps(k, ensure_ascii=False)}')
        text = _drop_empty_sections(text)
        left = glyphs._toml().loads(text)
        if _has_entries(left):
            glyphs._save(path, text)
        else:
            path.unlink()
            tables.clear()
    return done


def tidy_shapes(folder):
    """Remove from the user's shapes files in `folder` the signatures the packaged library holds alike, for that
    family or one it extends; a file left empty goes. Returns what was removed, one line per family."""
    done = []
    for fam, chars in shapes.read_folder(folder).items():
        with packaged_only():
            lib = shapes.library()
            fams = [fam] + (tables.ancestors(fam) if tables.path(fam).exists() else [])
            known = {c: [s for f in fams for s in lib.get(f, {}).get(c, [])] for c in chars}
        kept, n = {}, 0
        for c, sigs in chars.items():
            left = [s for s in sigs if not any(shapes.same(s, t) for t in known[c])]
            n += len(sigs) - len(left)
            if left:
                kept[c] = left
        if not n:
            continue
        path = pathlib.Path(folder) / f'{fam}{shapes.SUFFIX}'
        if kept:
            shapes.write(path, kept)
        else:
            path.unlink()
        shapes.library.cache_clear()
        done.append(f'{path.name}: {n} shape{"s" if n > 1 else ""}')
    return done


def tidy(folder=None):
    """Both tidies on the user's folder (default `tables.USER`). Returns what was removed."""
    folder = folder or tables.USER
    if folder is None or not pathlib.Path(folder).is_dir():
        return []
    return tidy_tables(folder) + tidy_shapes(folder)


def tidy_if_changed(folder=None):
    """`tidy`, once after each change of the packaged data (its fingerprint kept in the user's folder). Never
    raises (a side job: errors are logged). Returns what was removed."""
    folder = folder or tables.USER
    try:
        if folder is None or not pathlib.Path(folder).is_dir():
            return []
        stamp = pathlib.Path(folder) / STAMP
        now = fingerprint()
        if stamp.exists() and stamp.read_text(encoding='utf-8').strip() == now:
            return []
        done = tidy(folder)
        stamp.write_text(now + '\n', encoding='utf-8')
        for line in done:
            log.info('your glyph data: %s, now in ungrave\'s own data: removed', line)
        return done
    except Exception as e:  # (a side job: a conversion never fails for it)
        log.warning('tidying the glyph data in %s failed: %s', folder, e)
        return []
