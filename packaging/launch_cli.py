"""Entry point of the frozen app's console program `ungrave-cli`: the command line (`cli.main`), or, with
`--worker JSON`, the window's conversion process (`gui.worker`, started by `gui.app.worker_command`)."""
import contextlib
import io
import sys

# music21 prints a notice at import when matplotlib is missing: the app leaves it out on purpose (never used)
with contextlib.redirect_stderr(io.StringIO()):
    import music21  # noqa: F401

if __name__ == '__main__':
    if sys.argv[1:2] == ['--worker']:
        from ungrave.gui import worker
        sys.exit(worker.main(sys.argv[2:]))
    from ungrave.cli import main
    sys.exit(main())
