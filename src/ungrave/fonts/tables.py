"""Glyph tables as data: `fonts/data/<family>.toml`, one section per role.

This is the one place where a font character gets its meaning. To teach ungrave a glyph, add a line to the
family's file under the section of its role (`ungrave-glyphs score.pdf` prints the lines to add,
`--wizard` asks and writes them):

    [notehead]
    "U+E0A4" = "black"     # noteheadBlack

Keys are the character *after* the family's `decode` (Maestro/Opus: the Mac Roman character of the font
byte, written as is: "œ"; SMuFL: the codepoint, "U+E0A4"). A key "U+XXXX" always means that codepoint.
A file may say `extends = "<family>"`: its sections are merged over that family's (entry by entry); a parent's
character keeps its meanings unless the file lists it in `[unset] chars = [...]` (the parent's characters it doesn't
read: one family's byte is another's letter when the two encodings differ).

User data: a file of the same name in the user's data folder (`USER`: `$UNGRAVE_DATA`, else the platform's
per-user data folder; written by the GUI and `ungrave-glyphs --user`) is merged over the packaged one (`own`):
its entries win, and a character it defines leaves every other section of the packaged file. A family may
exist there alone.

Sections and the profile attribute (`vector.BASE`) each one fills:
"""
import functools
import pathlib
import re
from fractions import Fraction as F

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

# the packaged tables; `$UNGRAVE_TABLES`: a copy of them to read instead (tests: a process run with tables changed)
DATA = pathlib.Path(__import__('os').environ.get('UNGRAVE_TABLES') or pathlib.Path(__file__).with_name('data'))


def user_dir():
    """The user's glyph data folder: `$UNGRAVE_DATA` (empty: none), else the platform's per-user data folder
    (%APPDATA%\\ungrave\\fonts, ~/Library/Application Support/ungrave/fonts, $XDG_DATA_HOME/ungrave/fonts)."""
    import os
    import sys
    env = os.environ.get('UNGRAVE_DATA')
    if env is not None:
        return pathlib.Path(env) if env else None
    home = pathlib.Path.home()
    if sys.platform == 'win32':
        base = pathlib.Path(os.environ.get('APPDATA') or home / 'AppData' / 'Roaming')
    elif sys.platform == 'darwin':
        base = home / 'Library' / 'Application Support'
    else:
        base = pathlib.Path(os.environ.get('XDG_DATA_HOME') or home / '.local' / 'share')
    return base / 'ungrave' / 'fonts'


USER = user_dir()  # (None: no user data; tests set it)


def _frac(v):
    return F(v) if isinstance(v, (int, str)) else F(v).limit_denominator(64)


# role (section) -> (profile attribute, value parser, what the value is)
ROLES = {
    'notehead': ('NOTEHEADS', str, "'black', 'half', 'whole', 'breve', 'longa' (its stem drawn with it); "
                                   "another shape after it: 'black x', 'half diamond' (`HEAD_SHAPES`)"),
    'rest': ('RESTS', _frac, "duration in quarters: 1, \"1/2\", 4 (whole), 8 (breve), 16 (longa)"),
    'accidental': ('ACCID', int, "alteration in semitones: -1 flat, 0 natural, 1 sharp, 2, -2"),
    'clef': ('CLEFS', str, "'treble', 'treble8', 'treble8va', 'treble15ma', 'bass', 'bass8', 'c' (line from its position), "
                           "'percussion'"),
    'time_digit': ('TIME_DIGITS', int, "the digit's value"),
    'time_symbol': ('TIME_SYMBOLS', tuple, "[beats, beat type, symbol]: [4, 4, \"common\"]"),
    'flag': ('FLAGS', int, "number of beams it stands for: 1 eighth, 2 sixteenth..."),
    'tremolo': ('TREMOLOS', int, "number of strokes across the stem (a measured tremolo): 1 eighths, 2 16ths..."),
    'tuplet_digit': ('TUPLET_DIGITS', int, "the digit's value"),
    'articulation': ('ARTIC', str, "'accent', 'staccato', 'tenuto', 'staccatissimo', 'marcato', 'fermata', "
                                   "'fermata-below', 'breath', 'caesura', 'caesura-single'; ornaments: 'trill', 'mordent', 'inverted-mordent', "
                                   "'turn', 'inverted-turn'; strings: 'up-bow', 'down-bow', 'harmonic'; 'arpeggio' (a wiggle segment left of a chord); several "
                                   "drawn as one glyph: 'accent staccato'"),
    'dynamic': ('DYN', str, "the letters it spells: 'p', 'mf', 'sfz' (single letters are joined)"),
    'metronome_note': ('MET_NOTES', str, "note value of a metronome mark: 'quarter', 'half', 'eighth'..."),
    'note': ('NOTES', tuple, "a note drawn as one glyph, head and stem: [head, stem], e.g. [\"black\", \"up\"]"),
}
# [symbol]: other symbols, "glyph" = which one (dot, met_dot, clef8 and time_plus are one glyph each; the
# others may have several); [blank] chars: known glyphs with nothing to read
SYMBOLS = {
    'dot': ('DOT', 'augmentation dot (also read as staccato where ARTIC says so)'),
    'met_dot': ('MET_DOT', 'the dot of a dotted metronome note'),
    'acc_paren': ('ACC_PAREN', 'parentheses around a cautionary accidental'),
    'clef8': ('CLEF8', "a separate '8' under/over a clef (octave clef)"),
    'time_plus': ('TIME_PLUS', "the '+' of an additive time signature"),
    'brace': ('BRACE_GLYPHS', 'brace/bracket glyphs joining the staves of a system'),
    'bracket_ends': ('BRACKET_ENDS', 'the hooks at the ends of a bracket (join nothing)'),
    'dyn_extra': ('DYN_EXTRA', 'glyphs that may be part of a dynamic run without naming it'),
    'repeat_dot': ('REPEAT_DOTS', 'the dots of a repeat barline, when not the augmentation dot'),
    'repeat_dots': ('REPEAT_PAIRS', 'one glyph drawing both dots of a repeat barline'),
    'segno': ('SEGNO', 'the segno sign'),
    'coda': ('CODA', 'the coda sign'),
    'elision': ('ELISION', 'the tie under two syllables on one note, where it stands between them on their line (elsewhere the '
                           'character is not read)'),
    'line': ('LINE_GLYPHS', 'glyphs drawing straight lines: staff lines, stems, barlines (Encore): read as lines from '
                            'their ink'),
}
TODO_DOC = """
[todo]: entries written by `ungrave-glyphs --write` or `--wizard`, one per unknown character, for you to complete:

    "U+E566" = { role = "blank", value = "", ok = false, why = "15x p2 x301; SMuFL ornamentTrill (Trill)" }

The key (the character) is written by the tool: no character to type. Check the guess (`--sheet` shows each
character in context), set `role` and `value` (a section name above and its value, "symbol" with which symbol
as value, or "blank"), then `ok = true`: the entry is read like one of its section. Entries with
`ok = false` are not read. `--wizard` writes its answers to their sections directly, and moves completed
entries there when it starts (`glyphs.settle`).
"""
ONE_CHAR = ('dot', 'met_dot', 'clef8', 'time_plus')  # symbols with exactly one glyph
SYMBOL_DOC = 'other symbols: ' + ', '.join(f"'{k}'" for k in SYMBOLS)
__doc__ += ''.join(f"\n- [{r}] -> {a}: {d}" for r, (a, _, d) in ROLES.items()) \
    + ''.join(f"\n- [symbol] \"glyph\" = \"{k}\" -> {a}: {d}" for k, (a, d) in SYMBOLS.items()) \
    + "\n- [blank] chars -> IGNORED: known glyphs with nothing to read (spaces, drawn decorations); a glyph in no\n" \
    + "  section is unknown, and reported\n" \
    + "Other sections hold a family's own data (Opus's OpusSpecial bytes, Emmentaler's glyph names).\n" + TODO_DOC

_CODE = re.compile(r'^U\+([0-9A-Fa-f]{4,6})$')


def char(key):
    """A table key as a character: "U+E0A4" -> '\\ue0a4'; anything else as is."""
    m = _CODE.match(key)
    return chr(int(m.group(1), 16)) if m else key


def chars(v):
    """A [symbol] value (a string, or a list of keys) as a string of characters."""
    return ''.join(char(k) for k in v) if isinstance(v, list) else char(v)


def key(c):
    """The TOML key for a character: printable non-private characters as is, others as "U+XXXX"."""
    import unicodedata
    if len(c) == 1 and (not c.isprintable() or c.isspace() or unicodedata.category(c) in ('Co', 'Cn', 'Mn')
                        or 0xE000 <= ord(c) <= 0xF8FF or c in '"\\'):
        return f"U+{ord(c):04X}"
    return c


def path(family):
    """The packaged data file of a family."""
    return DATA / f"{family}.toml"


def user_path(family):
    """The family's file in the user's data folder (it may not exist), or None (no user data)."""
    return USER / f"{family}.toml" if USER is not None else None


def exists(family):
    """Whether a data file defines the family (packaged or the user's)."""
    u = user_path(family)
    return path(family).exists() or (u is not None and u.exists())


def _keys(d):
    """The characters (keys) the role, symbol and blank sections of a file's dict give a meaning."""
    out = set()
    for sec, v in d.items():
        if (sec in ROLES or sec == 'symbol') and isinstance(v, dict):
            out |= set(v)
        elif sec == 'blank' and isinstance(v, dict):
            out |= set(v.get('chars', []))
        elif sec == 'todo' and isinstance(v, dict):
            out |= {k for k, e in v.items() if isinstance(e, dict) and e.get('ok')}
    return out


def overlay(base, user):
    """A packaged file's dict with the user's merged over it: sections entry by entry, the user's entries
    winning; a character the user's file defines is taken out of the packaged file's other sections, and a
    one-glyph symbol (dot, clef8...) it defines replaces the packaged one; [blank] characters are joined."""
    mine = _keys(user)
    out = {}
    for sec, v in base.items():
        if not isinstance(v, dict):
            out[sec] = v
        elif sec in ROLES or sec == 'symbol':
            out[sec] = {k: w for k, w in v.items() if k not in mine
                        and not (sec == 'symbol' and w in ONE_CHAR and w in user.get('symbol', {}).values())}
        elif sec == 'blank':
            out[sec] = dict(v, chars=[k for k in v.get('chars', []) if k not in mine])
        elif sec == 'todo':
            out[sec] = {k: e for k, e in v.items() if k not in mine}
        else:
            out[sec] = dict(v)
    for sec, v in user.items():
        if sec == 'blank' and isinstance(out.get(sec), dict):
            chars_ = out[sec].get('chars', [])
            out[sec] = {**out[sec], **v, 'chars': chars_ + [k for k in v.get('chars', []) if k not in chars_]}
        elif isinstance(v, dict) and isinstance(out.get(sec), dict):
            out[sec].update(v)
        else:
            out[sec] = v
    return out


def _load_file(p):
    with open(p, 'rb') as f:
        return tomllib.load(f)


@functools.lru_cache(maxsize=None)
def own(family):
    """The family's file as written (no `extends` merge), with the user's file of that name merged over it
    (`overlay`)."""
    p, u = path(family), user_path(family)
    if u is None or not u.exists():
        return _load_file(p)
    return overlay(_load_file(p), _load_file(u)) if p.exists() else _load_file(u)


CACHES = []  # cached functions built on the files (fonts.generic adds its own)


def clear():
    """Forget the files read and what was built on them (after writing one, or changing DATA)."""
    for f in [own, raw] + CACHES:
        f.cache_clear()


@functools.lru_cache(maxsize=None)
def raw(family):
    """The family's file, merged over the one it `extends` (sections merged entry by entry; [font] is
    `font_section`'s business)."""
    d = dict(own(family))
    base = d.pop('extends', None)
    if base is None:
        return d
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in raw(base).items() if k != 'font'}
    # [unset] chars: the parent's characters this family doesn't read (taken out of every section of the parent's)
    gone = set(d.pop('unset', {}).get('chars', []))
    if gone:
        for sec, v in out.items():
            if sec in ROLES or sec == 'symbol':
                out[sec] = {k: w for k, w in v.items() if k not in gone}
            elif sec == 'blank':
                out[sec] = dict(v, chars=[k for k in v.get('chars', []) if k not in gone])
    for sec, v in d.items():
        if sec == 'symbol' and isinstance(out.get(sec), dict):
            # a one-glyph symbol (dot, clef8...) replaces the parent's
            out[sec] = {k: w for k, w in out[sec].items() if not (w in ONE_CHAR and w in v.values())}
        if isinstance(v, dict) and isinstance(out.get(sec), dict):
            out[sec].update(v)
        else:
            out[sec] = v
    return out


# notehead shapes other than the usual one, as MusicXML names them (<notehead>): a [notehead] value is the
# head's kind, then its shape if another ("black x", "half diamond", "black inverted triangle")
HEAD_SHAPES = ('x', 'circle-x', 'cross', 'diamond', 'triangle', 'inverted triangle', 'left triangle', 'square',
               'rectangle', 'slash', 'back slashed', 'slashed', 'circled', 'circle dot', 'arrow up', 'arrow down',
               'cluster', 'none')
HEAD_KINDS = ('black', 'half', 'whole', 'breve', 'longa')


def head_value(v):
    """(kind, shape or None) of a [notehead] value; ValueError if it isn't one."""
    kind, _, shape = str(v).strip().partition(' ')
    shape = ' '.join(shape.split()) or None
    if kind not in HEAD_KINDS or (shape is not None and shape not in HEAD_SHAPES):
        raise ValueError(f"notehead {v!r}: one of {', '.join(HEAD_KINDS)}, then optionally a shape: "
                         f"{', '.join(HEAD_SHAPES)}")
    return kind, shape


def split_heads(out):
    """NOTEHEADS values as kinds, their shapes in HEAD_SHAPES (only when NOTEHEADS is set)."""
    if 'NOTEHEADS' in out:
        heads = {c: head_value(v) for c, v in out['NOTEHEADS'].items()}
        out['NOTEHEADS'] = {c: k for c, (k, _) in heads.items()}
        out['HEAD_SHAPES'] = {c: s for c, (_, s) in heads.items() if s}
    return out


def load(family):
    """Profile attributes (`vector.profile(**load('smufl'))`) from the family's data file. Only the roles
    present in the file are set (an empty section sets an empty table). A [notehead] value's shape goes to
    HEAD_SHAPES (`split_heads`)."""
    d = raw(family)
    out = {}
    for role, (attr, parse, _) in ROLES.items():
        if role in d:
            out[attr] = {char(k): parse(v) for k, v in d[role].items()}
    for k, v in d.get('symbol', {}).items():
        if v not in SYMBOLS:
            raise ValueError(f"{path(family)}: [symbol] {k}: {v!r} is not one of {', '.join(SYMBOLS)}")
        attr = SYMBOLS[v][0]
        if v in ONE_CHAR and attr in out:
            raise ValueError(f"{path(family)}: [symbol] {v!r} is one glyph: {key(out[attr])!r} and {k!r}")
        out[attr] = out.get(attr, '') + char(k)
    if 'blank' in d:
        out['IGNORED'] = set(chars(d['blank'].get('chars', [])))
    for k, e in d.get('todo', {}).items():
        # completed [todo] entries (see TODO_DOC)
        if not e.get('ok'):
            continue
        c, role, v = char(k), e.get('role'), e.get('value')
        if role in ROLES:
            attr, parse, _ = ROLES[role]
            out[attr] = dict(out.get(attr, {}), **{c: parse(v)})
        elif role == 'symbol' and v in SYMBOLS:
            attr = SYMBOLS[v][0]
            # (one character: dot, met_dot, clef8, time_plus; the others are sets of characters)
            out[attr] = c if v in ONE_CHAR else out.get(attr, '').strip('\0') + c
        elif role == 'blank':
            out['IGNORED'] = out.get('IGNORED', set()) | {c}
        else:
            raise ValueError(f"{path(family)}: [todo] {k}: role {role!r} / value {v!r} not understood")
    return split_heads(out)


def section(family, name):
    """Another section of a family's file (its own data), keys as characters."""
    return {char(k) if isinstance(k, str) else k: v for k, v in raw(family).get(name, {}).items()}


# [font]: what makes a data file a font family of its own (read without Python: fonts/generic.py)
FONT_KEYS = {
    'names': "font names (subset prefix left out) that are this family; [] or absent: recognised by content",
    'encoding': "how the PDF gives its characters: 'unicode' (as they are), 'symbol' (U+F000 + byte, or Mac "
                "Roman text: decoded as Mac Roman), 'glyph-names' (read by the glyph names the PDF stores)",
    'program': "whose drawing habits to read with: 'generic' or a backend (musescore, finale, sibelius, capella...)",
    'extra_fonts': "other fonts whose glyphs are music symbols of this family",
}
# profile settings a [font] may give (vector.BASE explains each); lists are read as tuples
FONT_SETTINGS = ('music_fonts_by_heads', 'TEXT_SYMBOLS', 'TEXT_SYMBOL_MAP', 'TEXT_SYMBOL_FONTS', 'DOT_IN_BOX',
                 'BRACE_HEIGHT', 'TIME_DIGIT_DY', 'TIME_SYMBOL_DY', 'MET_FONTS', 'FLAG_AT_HEAD')
__doc__ += ("\n[font] (optional): the file is a font family of its own, read with no Python module:\n"
            + ''.join(f"- {k}: {d}\n" for k, d in FONT_KEYS.items())
            + f"- and any of {', '.join(FONT_SETTINGS)} (see vector.BASE)\n"
              "A family `extends`-ing another takes its [font] settings, except `names`.\n")


def font_section(family):
    """The family's [font] settings, merged over those of the family it `extends` (`names` not inherited).
    {} for a family whose files have none. Unknown keys are an error."""
    d = own(family)
    out = dict(font_section(d['extends'])) if 'extends' in d else {}
    out.pop('names', None)
    f = d.get('font', {})
    bad = set(f) - set(FONT_KEYS) - set(FONT_SETTINGS)
    if bad:
        raise ValueError(f"{path(family)}: [font] {', '.join(sorted(bad))} not understood; known: "
                         f"{', '.join(list(FONT_KEYS) + list(FONT_SETTINGS))}")
    out.update(f)
    return {k: tuple(v) if isinstance(v, list) else v for k, v in out.items()}


def ancestors(family):
    """The families `family` extends, nearest first."""
    out = []
    while family and exists(family):
        family = own(family).get('extends')
        if family:
            out.append(family)
    return out


def data_families():
    """The families defined by a data file with its own [font] section, by name."""
    files = set(DATA.glob('*.toml')) | (set(USER.glob('*.toml')) if USER is not None and USER.is_dir() else set())
    return sorted({p.stem for p in files if 'font' in own(p.stem)})


# the role sets callers use (see `known`)
ALL = tuple(ROLES) + tuple(SYMBOLS) + ('blank',)
# what a staff's glyphs may be without being reported as unknown (`staff.parse_staff`; metronome notes are
# read from texts, not staves)
STAFF_ROLES = ('notehead', 'note', 'rest', 'accidental', 'clef', 'time_digit', 'time_symbol', 'flag', 'tremolo',
               'tuplet_digit', 'articulation', 'dynamic', 'dot', 'clef8', 'time_plus', 'brace', 'bracket_ends', 'segno', 'coda',
               'blank')


def known(fnt, roles=ALL):
    """The characters a profile reads in the given roles (table keys, [symbol] characters, blank ones)."""
    out = set()
    for r in roles:
        if r in ROLES:
            out |= set(getattr(fnt, ROLES[r][0]))
        elif r in SYMBOLS:
            out |= set(getattr(fnt, SYMBOLS[r][0]))
        elif r == 'blank':
            out |= set(fnt.IGNORED)
    return out


def roles_of(fnt, c):
    """Every (role, value) character `c` has in profile `fnt` (Capella's '.': dot and staccato)."""
    out = [(r, getattr(fnt, attr)[c]) for r, (attr, _, _) in ROLES.items() if c in getattr(fnt, attr)]
    out += [('symbol', k) for k, (attr, _) in SYMBOLS.items() if c and c in getattr(fnt, attr)]
    if c in fnt.IGNORED:
        out.append(('blank', None))
    return out


def role_of(fnt, c):
    """(role, value) of character `c` in profile `fnt`, or None. A character in several roles (Maestro's
    '.': dot and staccato) gives the first."""
    for r, (attr, _, _) in ROLES.items():
        t = getattr(fnt, attr)
        if c in t:
            return r, t[c]
    for k, (attr, _) in SYMBOLS.items():
        if c and c in getattr(fnt, attr):
            return 'symbol', k
    if c in fnt.IGNORED:
        return 'blank', None
    return None
