"""Entry point of the frozen app's window (PyInstaller): `gui.app.main`."""
import contextlib
import io
import sys

# music21 prints a notice at import when matplotlib is missing: the app leaves it out on purpose (never used)
with contextlib.redirect_stderr(io.StringIO()):
    import music21  # noqa: F401

from ungrave.gui.app import main

if __name__ == '__main__':
    sys.exit(main())
