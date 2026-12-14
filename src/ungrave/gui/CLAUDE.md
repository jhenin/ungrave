# The window (`ungrave`; Qt through PySide6-Essentials)

- PySide6 is a regular dependency, so that `uvx ungrave` opens the window with nothing installed. (Tk was dropped: uv's Python has no
  anti-aliased text in it on Linux.)
- A conversion is `worker.py` in a process of its own (`app.Job`): backend profiles are built at import, so new glyph answers are read
  only by a new process, and Cancel can stop it. Background work is polled by a QTimer, not Qt signals.
- `app.py`: what needs no display (settings in `gui.json` beside the user data, the job, the glyph panel's values). `window.py`: the
  window. The workflow is convert -> check -> save: tabs for fixes (Unknown characters, Diagnosis) stay hidden until needed, what needs
  fixing goes in the info bar (`guide`). Pages are rendered at the screen's pixel ratio.
- `updates.py`: opt-in, asked once on the second launch; GitHub's latest release at most once a day; a newer one is a header link. A
  development build never checks; the web app updates itself.
- `ungrave --smoke` opens and closes the window. Tests run with `QT_QPA_PLATFORM=offscreen`. `scripts/screenshots.py` makes the
  download page's pictures.
