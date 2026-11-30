"""Sibelius backend: PDFs from Sibelius (seen: Sibelius 7.5 through a PostScript driver and Distiller),
music fonts Opus and OpusSpecial, dynamics in OpusText.

Same drawing conventions as MuseScore (stroked staff lines, thin stems, thicker barlines, filled beams
and slurs), so it runs the `vector` pipeline with a profile. Opus is a symbol font with the same
character layout as Finale's Maestro (U+F000 + byte, decoded as Mac Roman: 'œ' black notehead...);
OpusSpecial holds a few more symbols (rest dots, the treble-8 clef, braces, bracket ends), mapped
here onto the Maestro characters.
"""
from . import vector
from .fonts import opus
from .fonts.opus import (MUSIC_FONTS, SPECIAL, SPECIAL_FONTS, TEXT_FONTS, TUPLET_GLYPHS,  # noqa: F401 (re-exported)
                         byte_of, decode, font_name)

OPUS = vector.profile(
    opus.FONT,
    # (taken over from the Finale profile when this one was derived from it: to be measured, not assumed)
    text_tuplets=False, voices=vector.layer_voices, dyn_above_bias=0.5, LYRIC_HYPHEN_SPLIT=True,
    LYRIC_DASH_HYPHEN=True,  # "be-" then "lieve": the hyphen typed at the end of the syllable (Sibelius 2022)
    ITALIC_DYNAMICS=True)  # dynamics may be typed in the italic text font ("f" in Times, Sibelius 2022)
PROFILE = OPUS


def detect(doc):
    """True for a PDF whose music font is Sibelius's Opus (or OpusStd)."""
    for page in list(doc)[:2]:
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    if font_name(s["font"]) in MUSIC_FONTS and any(decode(c["c"]) == 'œ' for c in s["chars"]):
                        return True
    return False


def convert(src, dst, first_page=None, last_page=None):
    """Convert PDF `src` to MusicXML `dst`. Returns the list of warnings."""
    return vector.convert(src, dst, first_page, last_page, fnt=OPUS)
