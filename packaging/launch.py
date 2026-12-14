"""Entry point of the frozen app's window (PyInstaller): `gui.app.main`."""
import sys

from ungrave.gui.app import main

if __name__ == '__main__':
    sys.exit(main())
