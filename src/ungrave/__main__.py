"""`python -m ungrave`: the window, as the `ungrave` command (the command line: `python -m ungrave.cli`)."""
import sys

from .gui.app import main

sys.exit(main())
