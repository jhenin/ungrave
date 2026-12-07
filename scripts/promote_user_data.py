"""What a user's glyph data adds to ungrave's own (`src/ungrave/fonts/data`), and (--apply) adding it.

Usage: python scripts/promote_user_data.py [--from FOLDER] [--apply] [--wrong FAMILY:CHARS ...]
FOLDER: a user data folder (default: yours, `tables.USER`). Lists, per family:
- table entries: new (no packaged meaning), or differing from the packaged one (an override: listed, never applied);
  a glyph name for a character no section of the family reads is listed only (it would change nothing);
- shapes: signatures the packaged library lacks, with a check: a signature that is also another character's in a
  packaged family (learned under the wrong character or family?).
--apply writes the new table entries into the packaged files (`glyphs.set_entry` / `set_name`, each marked "(U)": a
user's answer) and the new signatures into `<family>.shapes.json` (skipping those flagged by the check, and the
characters given by --wrong, e.g. maestro:#&2: learned under the wrong family, they are also removed from FOLDER),
then tidies FOLDER (`fonts.userdata.tidy`): what is now packaged leaves it.
A family of the user's own (no packaged file) is only listed: copy its file into the data folder by hand.
"""
import argparse
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ungrave import glyphs  # noqa: E402
from ungrave.fonts import shapes, tables, userdata  # noqa: E402


def show(k):
    c = tables.char(k)
    return f"{k!r} (U+{ord(c):04X})" if len(c) == 1 and not c.isascii() else repr(k)


def read_anywhere(fam, c):
    """Whether a role, symbol or blank section of the family (merged through `extends`) gives character `c` a
    meaning."""
    return bool(userdata._meanings(tables.raw(fam), tables.key(c)))


def table_additions(folder):
    """[(family, section, key, value, packaged meanings or None)] of the user's table files."""
    out = []
    for path in sorted(pathlib.Path(folder).glob('*.toml')):
        mine = userdata._user_toml(path)
        if not mine:
            continue
        fam = path.stem
        with userdata.packaged_only():
            if not tables.path(fam).exists():
                out.append((fam, None, None, None, None))
                continue
            base = tables.raw(fam)
            same = set(userdata.redundant(fam, mine))
            for sec, v in mine.items():
                if not isinstance(v, dict) or sec == 'font':
                    continue
                items = [(k, None) for k in v.get('chars', [])] if sec == 'blank' else list(v.items())
                for k, w in items:
                    if (sec, k) in same:
                        continue
                    if sec == 'names':
                        had = base.get('names', {}).get(k)
                        if not had and not read_anywhere(fam, tables.char(w)):
                            had = {('reads nothing', w)}
                        out.append((fam, sec, k, w, had and {('names', had)} if isinstance(had, str) else had))
                    else:
                        had = userdata._meanings(base, k)
                        out.append((fam, sec, k, w, had or None))
    return out


def shape_additions(folder):
    """{family: {character: [(signature, [(family, character) it also is in the packaged library])]}}."""
    out = {}
    with userdata.packaged_only():
        lib = shapes.library()
        for fam, chars in shapes.read_folder(folder).items():
            fams = [fam] + (tables.ancestors(fam) if tables.path(fam).exists() else [])
            for c, sigs in chars.items():
                for s in sigs:
                    if any(shapes.same(s, t) for f in fams for t in lib.get(f, {}).get(c, [])):
                        continue
                    also = sorted({(f, d) for f, cs in lib.items() for d, ts in cs.items() if d != c
                                   for t in ts if shapes.same(s, t)})
                    out.setdefault(fam, {}).setdefault(c, []).append((s, also))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--from', dest='folder', help="a user data folder (default: yours)")
    ap.add_argument('--apply', action='store_true', help="write the new entries into the packaged data")
    ap.add_argument('--wrong', nargs='*', default=[], metavar='FAMILY:CHARS',
                    help="shapes learned under the wrong family: not added, removed from FOLDER (with --apply)")
    a = ap.parse_args(argv)
    folder = pathlib.Path(a.folder) if a.folder else tables.USER
    if folder is None or not folder.is_dir():
        sys.exit(f"no user data folder ({folder})")
    tables.USER = folder
    tables.clear()
    skip = {}
    for s in a.wrong:
        fam, _, cs = s.partition(':')
        skip.setdefault(fam, set()).update(cs)

    print(f"user data: {folder}\n\ntables:")
    entries = table_additions(folder)
    for fam, sec, k, w, had in entries:
        if sec is None:
            print(f"  {fam}: a family of the user's own (copy {fam}.toml into the data folder by hand)")
        else:
            print(f"  {fam} [{sec}] {show(k)} = {json.dumps(w, ensure_ascii=False)}: "
                  + ("new" if not had else "new, but no section reads that character: not applied"
                     if ('reads nothing', w) in had else
                     f"differs (packaged: {', '.join(f'[{s_}] {v}' for s_, v in sorted(had, key=str))})"))
    print("\nshapes:")
    adds = shape_additions(folder)
    for fam, chars in adds.items():
        n = sum(len(v) for v in chars.values())
        print(f"  {fam}: {n} new signature{'s' if n > 1 else ''} for {''.join(sorted(chars))}")
        for c, sigs in sorted(chars.items()):
            for s, also in sigs:
                if also:
                    print(f"    check {show(tables.key(c))}: also {', '.join(f'{f} {show(tables.key(d))}' for f, d in also)}")
    if not a.apply:
        return 0

    n = 0
    for fam, sec, k, w, had in entries:
        if sec is None or had:
            continue
        path = tables.path(fam)
        if sec == 'names':
            glyphs.set_name(path, k, tables.char(w))
            mark = json.dumps(k, ensure_ascii=False) + ' = '
        else:
            glyphs.set_entry(path, tables.char(k), sec, w)
            mark = json.dumps(k, ensure_ascii=False) + ' = '
        text = path.read_text(encoding='utf-8').split('\n')
        for i, line in enumerate(text):
            if line.startswith(mark) and '(U)' not in line:
                text[i] = line + ('  # (U)' if '#' not in line else ' (U)')
                break
        path.write_text('\n'.join(text), encoding='utf-8')
        n += 1
    m = 0
    for fam, chars in adds.items():
        path = shapes.PACKAGED / f'{fam}{shapes.SUFFIX}'
        data = shapes._read(path)
        for c, sigs in chars.items():
            if c in skip.get(fam, ()):
                continue
            for s, also in sigs:
                if not also:
                    data.setdefault(c, []).append(s)
                    m += 1
        shapes.write(path, data)
    for fam, cs in skip.items():
        user = folder / f'{fam}{shapes.SUFFIX}'
        data = shapes._read(user)
        gone = [c for c in cs if c in data]
        if gone:
            for c in gone:
                del data[c]
            shapes.write(user, data) if data else user.unlink()
            print(f"removed from {user}: {''.join(gone)} (learned under the wrong family)")
    shapes.library.cache_clear()
    tables.clear()
    print(f"\nadded {n} table entr{'ies' if n != 1 else 'y'} and {m} signature{'s' if m != 1 else ''}")
    for line in userdata.tidy(folder):
        print(f"  removed from {folder}: {line}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
