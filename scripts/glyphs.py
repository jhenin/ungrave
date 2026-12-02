"""What a PDF's fonts hold, what ungrave reads of them, and the entries to complete for the rest.

The same as the installed command `ungrave-glyphs` (`ungrave.glyphs.main`):

    python scripts/glyphs.py in.pdf [-p 1-3] [-s BACKEND] [--all] [--sheet s.pdf] [--write [FILE]] [--wizard]
                                    [--diagnose]

- the fonts, and the characters of the music fonts the tables don't read (UNKNOWN), with their glyph names,
  SMuFL meaning, where they are drawn and a guess; the lines they would take in src/ungrave/fonts/data/*.toml;
- `--sheet`: each unknown character in context (vector crops of the source pages, numbered);
- `--write`: append them to the data file as [todo] entries pre-filled with the guesses (complete role and
  value, set ok = true);
- `--wizard`: go through them one by one (menus; Enter takes the guess) and record the answers;
- a PDF no backend reads (or `--diagnose`): a strategy for its music font.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from ungrave.glyphs import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
