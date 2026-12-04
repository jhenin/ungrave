"""ungrave's graphical interface (Qt, through PySide6): convert a PDF, check the result beside the
source with the warnings marked, and teach ungrave the glyphs it doesn't read (`glyphs.prepare` / `Session`), then
convert again.

`app`: the window (`ungrave`, `python -m ungrave`); `worker`: one conversion in a process of its own.
"""
