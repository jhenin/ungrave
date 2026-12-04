"""`ungrave`: the window (`window.App`, Qt through PySide6) and what it uses that needs no display: its
settings, the conversion job (`Job`: `worker` in a process of its own), the value menus of the glyph panel, page
rendering."""
import json
import os
import pathlib
import queue
import re
import subprocess
import sys
import threading

QT_MISSING = ("ungrave's window needs Qt for Python (PySide6), a dependency of ungrave that can't be loaded here\n"
              "(installed without its dependencies?): pip install pyside6-essentials. Without a display, use the\n"
              "command line: ungrave-cli score.pdf")
CLI_HINT = ("usage: ungrave [score.pdf]   (opens the window)\n"
            "The command-line converter, with its options, is ungrave-cli:\n  ungrave-cli {args}")


# ---------- settings ----------

def settings_path():
    """Where the window remembers its options: beside the user's glyph data (`tables.USER`)."""
    from ..fonts import tables
    base = tables.USER.parent if tables.USER is not None else pathlib.Path.home() / '.ungrave'
    return base / 'gui.json'


def load_settings():
    try:
        return json.loads(settings_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_settings(d):
    try:
        p = settings_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, indent=1), encoding='utf-8')
    except OSError:
        pass  # (settings are a convenience)


def open_path(path):
    """Open a file with the system's default application."""
    path = str(path)
    if sys.platform == 'win32':
        os.startfile(path)  # noqa: (Windows only)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', path])
    else:
        subprocess.Popen(['xdg-open', path])


# ---------- the conversion, in a process of its own ----------

class Job:
    """A conversion run by `worker` in a new Python process (new glyph data is read there; it can be killed).
    `result()`: None while it runs, then the worker's dict (see `worker.run`)."""

    def __init__(self, **args):
        self.args = args
        self.q = queue.Queue()
        self.cancelled = False
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self.proc = subprocess.Popen([sys.executable, '-m', 'ungrave.gui.worker', json.dumps(args)],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                     text=True, encoding='utf-8', errors='replace', creationflags=flags)
        threading.Thread(target=self._wait, daemon=True).start()

    def _wait(self):
        out, err = self.proc.communicate()
        res = None
        for line in reversed(out.splitlines()):
            if line.startswith('{'):
                try:
                    res = json.loads(line)
                    break
                except ValueError:
                    pass
        if res is None:
            res = {'ok': False, 'unsupported': False,
                   'error': 'cancelled' if self.cancelled else
                   'the conversion stopped without a result' + (f":\n{err.strip()[-2000:]}" if err.strip() else '')}
        self.q.put(res)

    def result(self):
        try:
            return self.q.get_nowait()
        except queue.Empty:
            return None

    def cancel(self):
        self.cancelled = True
        if self.proc.poll() is None:
            self.proc.kill()


# ---------- the glyph panel's values ----------

DIGIT_ROLES = ('time_digit', 'tuplet_digit')


def value_options(role):
    """The menu of values for a role (labels), [] where a value is typed (digits, dynamics) or none is needed."""
    from ..glyphs import CHOICES
    return [label for _, label in CHOICES.get(role, ())]


def value_label(role, value):
    """The text the value widget shows for a value of a role ('' for none)."""
    from ..glyphs import CHOICES
    if value is None or value == '':
        return ''
    for v, label in CHOICES.get(role, ()):
        if v == value or str(v) == str(value):
            return label
    return ' '.join(map(str, value)) if isinstance(value, tuple) else str(value)


def value_help(role):
    """What to give as the value of a role."""
    from ..fonts import tables
    if role == 'blank':
        return 'known, nothing to read (spaces, decorations): no value'
    if role in DIGIT_ROLES:
        return 'the digit it shows, 0-9'
    if role == 'dynamic':
        return 'the letters it spells: p, f, mf, sfz...'
    if role == 'symbol':
        return 'which symbol: choose from the list'
    return 'choose, or type a value: ' + tables.ROLES[role][2]


def parse_value(role, text):
    """The value of a role from the value widget's text (a menu label or a typed value); ValueError if none."""
    from ..fonts import tables
    from ..glyphs import CHOICES, _typed_value
    text = text.strip()
    if role == 'blank':
        return ''
    for v, label in CHOICES.get(role, ()):
        if text == label:
            return v
    if role in DIGIT_ROLES:
        if len(text) == 1 and text.isdigit():
            return int(text)
        raise ValueError('one digit, 0-9')
    if role == 'dynamic':
        if re.fullmatch(r'[pmfszrn]+', text):
            return text
        raise ValueError('the letters of a dynamic (p, m, f, s, z, r, n)')
    if role == 'symbol':
        raise ValueError('choose a symbol from the list')
    v = _typed_value(role, text)
    if v is None:
        raise ValueError(f"not a value of {role}: {tables.ROLES[role][2]}")
    return v


# ---------- pictures ----------

def png_bytes(page, zoom, clip=None):
    """A PyMuPDF page (or the `clip` rectangle of it) rendered at `zoom` (pixels per point), as PNG bytes."""
    import pymupdf
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False)
    return pix.tobytes('png')


def main(argv=None):
    """`ungrave [score.pdf]`. Options (`--help`, `-o`...) are `ungrave-cli`'s: said, not run."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1 or any(a.startswith('-') for a in argv):
        import shlex
        print(CLI_HINT.format(args=' '.join(shlex.quote(a) for a in argv)), file=sys.stderr)
        return 2
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print(QT_MISSING, file=sys.stderr)
        return 1
    from .window import App
    qapp = QApplication.instance() or QApplication([sys.argv[0]])
    qapp.setApplicationName('ungrave')
    win = App(argv[0] if argv else None)
    win.show()
    return qapp.exec()


if __name__ == '__main__':
    raise SystemExit(main())
