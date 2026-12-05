"""Font families defined by their data file alone: `data/<family>.toml` with a [font] section (see `tables`).

Such a family needs no module: its tables, its encoding (`ENCODINGS`), its companion fonts and a few profile
settings are all in the file. `family_font` makes its `FONT` profile, `font_for` the one for a given PDF (an
encoding by glyph names reads that PDF's names), `profile` the profile a PDF is read with: the font's
attributes over the drawing habits of the program named in [font] (`program`), or `vector.BASE`'s.
"""
import functools

from .. import vector
from . import names, tables


def symbol_decode(c, font=None):
    """A symbol font's character: U+F000 + byte, decoded as Mac Roman (Maestro's layout: 'œ' black notehead);
    other characters (Mac Roman text written by some drivers) as they are."""
    o = ord(c)
    return bytes([o - 0xF000]).decode('mac_roman') if 0xF000 <= o <= 0xF0FF else c


def symbol_text_filter(s):
    """Spans made only of a symbol font's characters (e.g. a system separator) are not text."""
    return not all(0xF000 <= ord(c) <= 0xF0FF for c in s["text"].strip())


# encoding -> the profile attributes it sets ('glyph-names': a decode made per PDF, in `font_for`)
ENCODINGS = {
    'unicode': {},
    'symbol': {'decode': symbol_decode, 'text_filter': symbol_text_filter},
    'glyph-names': {},
}

# the profile attributes that follow from the font (the rest are the program's habits)
FONT_ATTRS = tuple(a for a, _, _ in tables.ROLES.values()) + tuple(a for a, _ in tables.SYMBOLS.values()) + (
    'IGNORED', 'HEAD_SHAPES', 'decode', 'text_filter', 'extra_fonts') + tables.FONT_SETTINGS


def settings(family):
    """The family's [font] section, checked (encoding, program)."""
    f = tables.font_section(family)
    enc = f.get('encoding', 'unicode')
    if enc not in ENCODINGS:
        raise ValueError(f"{tables.path(family)}: [font] encoding {enc!r}: one of {', '.join(ENCODINGS)}")
    return f


@functools.lru_cache(maxsize=None)
def family_font(family):
    """The family's FONT profile: its tables and [font] settings over `vector.BASE`."""
    f = settings(family)
    kw = dict(tables.load(family))
    kw.update(ENCODINGS[f.get('encoding', 'unicode')])
    if 'extra_fonts' in f:
        kw['extra_fonts'] = tuple(f['extra_fonts'])
    kw.update({k: f[k] for k in tables.FONT_SETTINGS if k in f})
    return vector.profile(**kw)


tables.CACHES.append(family_font)


def font_for(family, doc):
    """The family's profile for this PDF (an encoding by glyph names reads the PDF's own names; a [names]
    section maps names SMuFL doesn't know)."""
    fnt = family_font(family)
    f = settings(family)
    if f.get('encoding') == 'glyph-names':
        table = {n: tables.char(c) for n, c in tables.section(family, 'names').items()}
        fnt = vector.profile(fnt, decode=names.make_decode(doc, set(f.get('names', ())) | set(f.get('extra_fonts', ())),
                                                           table or None))
    return fnt


def program(family):
    """The program whose drawing habits a family's PDFs are read with ('generic': vector.BASE's)."""
    from . import CODE_PROGRAMS
    return CODE_PROGRAMS.get(family) or tables.font_section(family).get('program', 'generic')


def profile(family, doc, prog=None):
    """The profile to read this PDF with: the family's font attributes (`fonts.font_for`) over the habits of
    `prog` (default: the family's `program`): that backend's profile, or `vector.BASE` for 'generic'."""
    from .. import BACKENDS
    from . import font_for as fonts_font_for
    fnt = fonts_font_for(family, doc)
    prog = prog or program(family)
    if prog == 'generic':
        base = vector.BASE
    elif prog in BACKENDS and hasattr(BACKENDS[prog], 'PROFILE'):
        base = BACKENDS[prog].PROFILE
    else:
        raise ValueError(f"[font] program {prog!r}: 'generic' or one of {', '.join(BACKENDS)}")
    return vector.profile(base, **{a: getattr(fnt, a) for a in FONT_ATTRS})
