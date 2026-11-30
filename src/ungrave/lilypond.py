"""LilyPond backend: PDFs engraved by LilyPond (seen: 2.18 through Ghostscript), music font Emmentaler.

Ghostscript renumbers the characters of the embedded Emmentaler subsets in order of use (code 0, 1,
2...), but the font's /Encoding names each code in its /Differences array with Emmentaler's glyph
names ('noteheads.s2', 'clefs.G', 'rests.1'...). The names are read from the PDF and mapped to SMuFL
characters, so the MuseScore (SMuFL) tables are used. A name without a mapping is kept as '<name>' and
reported as an unknown glyph.
"""
import re

import pymupdf

from . import musescore, vector

# Emmentaler glyph name -> SMuFL character (musescore's tables)
NAMES = {
    'noteheads.sM1': '', 'noteheads.sM1double': '', 'noteheads.s0': '',
    'noteheads.s1': '', 'noteheads.s2': '',
    'rests.M1': '', 'rests.0': '', 'rests.0o': '', 'rests.1': '', 'rests.1o': '',
    'rests.2': '', 'rests.3': '', 'rests.4': '', 'rests.5': '', 'rests.6': '',
    'accidentals.flat': '', 'accidentals.natural': '', 'accidentals.sharp': '',
    'accidentals.doublesharp': '', 'accidentals.flatflat': '',
    'accidentals.leftparen': '', 'accidentals.rightparen': '',
    'clefs.G': '', 'clefs.G_change': '', 'clefs.F': '', 'clefs.F_change': '',
    'clefs.C': '', 'clefs.C_change': '',
    'timesig.C44': '', 'timesig.C22': '',
    'flags.u3': '', 'flags.d3': '', 'flags.u4': '', 'flags.d4': '',
    'flags.u5': '', 'flags.d5': '', 'flags.u6': '', 'flags.d6': '',
    'dots.dot': '',
    'scripts.sforzato': '', 'scripts.staccato': '', 'scripts.tenuto': '',
    'scripts.ustaccatissimo': '', 'scripts.dstaccatissimo': '',
    'scripts.umarcato': '', 'scripts.dmarcato': '',
    'scripts.ufermata': '', 'scripts.dfermata': '', 'scripts.rcomma': '',
    'f': '', 'm': '', 'p': '', 'r': '', 's': '', 'z': '',
    'brackettips.up': '', 'brackettips.down': '',  # ends of the system bracket: drawn, not read
}
NAMES.update({n: chr(0xe080 + i) for i, n in enumerate(
    ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine'))})
# glyphs of ancient notation (mensural, Gregorian...): in a modern edition, only the editor's display of the
# original (incipit, proportion signs above the staff)
ANCIENT = re.compile(r'mensural|petrucci|vaticana|medicaea|hufnagel|kievan|blackpetrucci')
# LilyPond's sizes of Emmentaler (staff heights in points): the small ones hold cue notes and editorial
# accidentals
FONTS = tuple(f'Emmentaler-{n}' for n in (11, 13, 14, 16, 18, 20, 23, 26))


def font_name(name):
    return name.split('+')[-1]


def differences(doc):
    """{font name: {code: glyph name}} from the /Differences of the Emmentaler fonts' encodings."""
    out = {}
    for page in doc:
        for xref, _, _, name, _, _ in page.get_fonts():
            name = font_name(name)
            if name not in FONTS or name in out:
                continue
            kind, enc = doc.xref_get_key(xref, 'Encoding')
            if kind == 'xref':
                kind, diff = doc.xref_get_key(int(enc.split()[0]), 'Differences')
            elif kind == 'dict':
                m = re.search(r'/Differences\s*(\[[^\]]*\])', enc)
                kind, diff = ('array', m.group(1)) if m else ('null', '')
            else:
                continue
            codes, code = {}, 0
            for tok in re.findall(r'/[^\s/\[\]]+|\d+', diff if kind == 'array' else ''):
                if tok[0] == '/':
                    codes[code] = tok[1:]
                    code += 1
                else:
                    code = int(tok)
            out[name] = codes
    return out


def make_decode(doc):
    """The `decode` hook for this PDF: Emmentaler characters -> SMuFL characters by glyph name. A code
    not in /Differences keeps its standard name (WinAnsi: '3' is 'three')."""
    diffs = differences(doc)
    std = {str(i): n for i, n in enumerate(('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven',
                                            'eight', 'nine'))}

    def decode(c, font=None):
        name = font_name(font or '')
        if name not in FONTS:
            return c
        g = diffs.get(name, {}).get(ord(c)) or std.get(c, c)
        if not g.strip():
            return g
        if ANCIENT.search(g):
            return ''  # original notation shown by the editor (incipit, signs above the staff): not read
        return NAMES.get(g, f'<{g}>')
    return decode


# LilyPond's italic text fonts (2.18: Century Schoolbook L; 2.20-2.22: TeX Gyre Schola; 2.24: C059): the '8'
# of an octave clef is a small italic digit set in one of them
ITALIC_FONTS = ('CenturySchL-Ital', 'TeXGyreSchola-Italic', 'C059-Italic')
CLEF8 = ''  # SMuFL clef8


def stacked_digits(s):
    """A span of digits set one above the other (a proportion '3/2' shown over the staff with the original
    mensuration sign): not a text."""
    cs = [(x, xe) for c, x, xe in s['chars'] if c.strip()]
    return not (s['text'].strip().isdigit() and len(cs) > 1 and all(abs(x - cs[0][0]) < 0.5 for x, _ in cs))


LILYPOND = vector.profile(
    musescore.SMUFL, LYRIC_GAP_SPLIT=None, SLUR_TIPS=False, extra_fonts=FONTS,
    TIME_DIGIT_DY=1,  # a time-signature digit's origin is its baseline
    CLEF8=CLEF8, TEXT_SYMBOLS=r'^8$', TEXT_SYMBOL_FONTS=ITALIC_FONTS, TEXT_SYMBOL_MAP={'8': CLEF8},
    text_filter=stacked_digits,
    IGNORED=musescore.SMUFL.IGNORED | {'', ' '})
PROFILE = LILYPOND


def detect(doc):
    """True for a PDF made by LilyPond (creator metadata)."""
    return 'lilypond' in ((doc.metadata or {}).get('creator') or '').lower()


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    fnt = vector.profile(LILYPOND, decode=make_decode(pymupdf.open(src)))
    return vector.convert(src, dst, first_page, last_page, fnt=fnt)
