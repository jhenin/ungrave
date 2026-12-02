"""Glyph names: what a PDF's fonts call their characters, and what such a name means.

A font may name its glyphs: a simple font's /Encoding /Differences (LilyPond through Ghostscript names each
code with Emmentaler's name), or the names inside the embedded font program (CFF charset, TrueType `post`,
read with fontTools when it is installed). Names made up by a subsetter (`glyph00012`, `uniF00D` for a
symbol font's code) say nothing and are left out.

A name is understood through SMuFL's names (`data/smufl_names.json`: every SMuFL glyph's name, codepoint and
description, from the SMuFL specification's `glyphnames.json`), `uniE0A4`-style names, and Emmentaler's
names (`data/emmentaler.toml`, [names]).
"""
import functools
import json
import re

from . import tables

# names that only number a glyph (made by subsetters and converters)
NO_NAME = re.compile(r'^(?:\.notdef|\.null|glyph\d+|g\d+|cid\d+|index\d+|gid\d+|uniF0[0-9A-F]{2}|uF0[0-9A-F]{2}|'
                     r'a\d+|space|nonmarkingreturn)$')
_UNI = re.compile(r'^(?:uni|u)([0-9A-Fa-f]{4,6})$')


@functools.lru_cache(maxsize=None)
def smufl():
    """{SMuFL name: (character, description)}."""
    with open(tables.DATA / 'smufl_names.json', encoding='utf-8') as f:
        return {n: (tables.char(c), d) for n, (c, d) in json.load(f).items()}


@functools.lru_cache(maxsize=None)
def smufl_by_char():
    """{character: (SMuFL name, description)} (the first name of a codepoint with several)."""
    out = {}
    for n, (c, d) in sorted(smufl().items()):
        out.setdefault(c, (n, d))
    return out


def smufl_name(c):
    """(SMuFL name, description) of a character, or None (not a SMuFL codepoint)."""
    return smufl_by_char().get(c)


def emmentaler_names():
    from . import emmentaler
    return emmentaler.NAMES


def meaningful(name):
    return bool(name) and not NO_NAME.match(name)


def to_smufl(name):
    """The SMuFL character a glyph name stands for, or None: a SMuFL name, 'uniE0A4'/'uE0A4' (in SMuFL's
    range), or an Emmentaler name."""
    if not meaningful(name):
        return None
    if name in smufl():
        return smufl()[name][0]
    m = _UNI.match(name)
    if m:
        c = chr(int(m.group(1), 16))
        return c if c in smufl_by_char() else None
    c = emmentaler_names().get(name)
    return c or None


# first words of the SMuFL names of common notation (preferred over lute, wind, chant... glyphs)
_COMMON = {'ornament', 'artic', 'fermata', 'breath', 'dynamic', 'note', 'notehead', 'rest', 'accidental', 'clef',
           'flag', 'time', 'tuplet', 'brace', 'bracket', 'segno', 'coda', 'keyboard', 'caesura', 'repeat', 'g', 'f',
           'c', 'aug', 'arpeggiato', 'tremolo', 'pedal'}


def smufl_candidates(name, n=6):
    """SMuFL glyphs whose names match a glyph name no table maps ('scripts.mordent' -> ornamentMordent...):
    [(SMuFL name, character, description)], best first. The name's words (split at dots, dashes, case and
    digits; 'u'/'d' prefixes for up/down dropped) are looked for in the SMuFL names."""
    words = [w.lower() for w in re.findall(r'[A-Za-z][a-z]*', name or '')]
    words = [w[1:] if len(w) > 3 and w[0] in 'ud' and w[1:] in ('fermata', 'marcato', 'staccatissimo', 'portato')
             else w for w in words if w not in ('scripts', 'script', 'noteheads', 'rests', 'clefs', 'accidentals',
                                                'flags', 'timesig', 'dots', 'ties', 'u', 'd', 's')]
    if not words:
        return []
    scored = []
    for sn, (c, desc) in smufl().items():
        low = sn.lower()
        hits = sum(w in low for w in words)
        if not hits:
            continue
        snw = [w.lower() for w in re.findall(r'[A-Z]?[a-z]+|\d+', sn)]
        exact = sum(w in snw for w in words)
        common = snw[0] in _COMMON
        # (words found as words, then glyphs of the common notation, then the shortest name: the plain glyph
        # before its variants)
        scored.append((-exact, -hits, not common, len(sn), sn, c, desc))
    return [t[-3:] for t in sorted(scored)[:n]]


def to_unicode(name):
    """The Unicode text of an Adobe glyph name ('oe' -> 'œ'), or None (needs fontTools)."""
    if not meaningful(name):
        return None
    try:
        from fontTools import agl
    except ImportError:
        return None
    u = agl.toUnicode(name)
    return u or None


# ---------- names in a PDF ----------

def _font_name(name):
    return (name or '').split('+')[-1]


def differences(doc, xref):
    """{code: glyph name} from a simple font's /Encoding /Differences, or {}."""
    kind, enc = doc.xref_get_key(xref, 'Encoding')
    if kind == 'xref':
        kind, diff = doc.xref_get_key(int(enc.split()[0]), 'Differences')
    elif kind == 'dict':
        m = re.search(r'/Differences\s*(\[[^\]]*\])', enc)
        kind, diff = ('array', m.group(1)) if m else ('null', '')
    else:
        return {}
    codes, code = {}, 0
    for tok in re.findall(r'/[^\s/\[\]]+|\d+', diff if kind == 'array' else ''):
        if tok[0] == '/':
            codes[code] = tok[1:]
            code += 1
        else:
            code = int(tok)
    return codes


def program_names(doc, xref):
    """{code: glyph name} from the embedded font program (TrueType cmap + post, CFF encoding + charset), or {}
    (no fontTools, no program, or no names). Codes are the font's byte codes (a symbol font's U+F0xx cmap
    entries are taken as bytes)."""
    try:
        import io
        from fontTools.ttLib import TTFont
    except ImportError:
        return {}
    try:
        _, ext, _, buf = doc.extract_font(xref)
    except Exception:
        return {}
    if not buf:
        return {}
    try:
        if ext in ('ttf', 'otf'):
            f = TTFont(io.BytesIO(buf), lazy=True)
            out = {}
            if 'cmap' in f:
                for t in f['cmap'].tables:
                    for code, g in t.cmap.items():
                        out.setdefault(code - 0xF000 if 0xF000 <= code <= 0xF0FF else code, g)
            return out
        if ext == 'cff':
            from fontTools.cffLib import CFFFontSet
            cs = CFFFontSet()
            cs.decompile(io.BytesIO(buf), None)
            top = cs[cs.fontNames[0]]
            enc = getattr(top, 'Encoding', None)
            if isinstance(enc, list):
                return {i: n for i, n in enumerate(enc) if n and n != '.notdef'}
    except Exception:
        return {}
    return {}


def glyph_names(doc, pages=3):
    """{font name (as PyMuPDF spells it in spans, without subset prefix): {code: glyph name}} for the fonts of
    the first pages, only meaningful names."""
    out = {}
    for page in list(doc)[:pages]:
        for xref, _, _, name, _, _ in page.get_fonts():
            key = _font_name(name)
            if key in out:
                continue
            names = differences(doc, xref) or program_names(doc, xref)
            out[key] = {c: n for c, n in names.items() if meaningful(n)}
    return out


def make_decode(doc, fonts, names_table=None, pages=None):
    """A `decode` hook reading the named fonts' characters by their glyph names: each code's name -> its SMuFL
    character (`to_smufl`), so the SMuFL tables read them. Other fonts' characters are returned as they are;
    a name with no meaning comes out as '<name>' (an unknown glyph, reported). `names_table` (name -> character)
    is tried first."""
    names = {f: n for f, n in glyph_names(doc, pages or len(doc)).items() if f in fonts}

    def decode(c, font=None):
        fn = _font_name(font)
        if fn not in names:
            return c
        g = names[fn].get(ord(c))
        if g is None:
            return c
        if names_table and g in names_table:
            return names_table[g]
        return to_smufl(g) or f'<{g}>'
    return decode
