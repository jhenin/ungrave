"""Text fonts that draw another alphabet than the one their characters are stored as (Cyrillic fonts older than Unicode):
`data/text_fonts.toml` says which letter each character is."""
import functools

from . import tables


@functools.lru_cache(maxsize=None)
def _all():
    data = tables.tomllib.loads((tables.DATA / 'text_fonts.toml').read_text(encoding='utf-8'))
    return {font: {tables.char(k) if k.startswith('U+') else k: v for k, v in letters.items()}
            for font, letters in data.items()}


def letters(font):
    """{character in the PDF: letter it draws} of a font (its name as the PDF gives it); empty for the other fonts."""
    return _all().get(font.split('+')[-1].split('-')[0], {})
