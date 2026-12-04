"""ungrave's graphical interface (Qt, through PySide6: the `gui` extra): convert a PDF, check the result beside the
source with the warnings marked, and teach ungrave the glyphs it doesn't read (`glyphs.prepare` / `Session`), then
convert again.

`app`: the window (`ungrave-gui`, `python -m ungrave.gui`); `worker`: one conversion in a process of its own.
"""
