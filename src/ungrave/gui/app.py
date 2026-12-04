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


def outside_env(env=None):
    """The environment for another program (a notation program opened on the result). A frozen app (PyInstaller,
    in an AppImage) points library and Qt paths at its own folder, so another Qt program would load our Qt
    libraries (MuseScore's AppImage failed so): PyInstaller keeps the original value of a variable it changes as
    `NAME_ORIG`; entries inside the app (its folder, the AppImage's mount) are removed from the others, and the
    AppImage's own variables dropped."""
    env = dict(os.environ if env is None else env)
    if not getattr(sys, 'frozen', False):
        return env
    roots = [getattr(sys, '_MEIPASS', None) or os.path.dirname(sys.executable)]
    appdir = env.get('APPDIR')
    if appdir and roots[0].startswith(appdir):  # (run from our AppImage)
        roots.append(appdir)
        for k in ('APPDIR', 'APPIMAGE', 'ARGV0', 'OWD'):
            env.pop(k, None)
    for k in [k for k in env if k.endswith('_ORIG')]:
        env[k[:-5]] = env.pop(k)
    for k in [k for k in env if k.startswith('_PYI_')]:
        del env[k]
    for k, v in list(env.items()):
        if any(r in v for r in roots):
            keep = [p for p in v.split(os.pathsep) if p and not any(p.startswith(r) for r in roots)]
            if keep:
                env[k] = os.pathsep.join(keep)
            else:
                del env[k]
    return env


def open_path(path):
    """Open a file with the system's default application."""
    path = str(path)
    if sys.platform == 'win32':
        os.startfile(path)  # noqa: (Windows only)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', path], env=outside_env())
    else:
        subprocess.Popen(['xdg-open', path], env=outside_env())


# ---------- the conversion, in a process of its own ----------

def worker_command():
    """How to start `worker`: in a frozen app (PyInstaller, packaging/), `sys.executable` is the window itself; the
    console program beside it, `ungrave-cli`, runs the worker when given `--worker` (a Windows window program
    has no standard output to report through)."""
    if getattr(sys, 'frozen', False):
        exe = pathlib.Path(sys.executable).with_name('ungrave-cli' + ('.exe' if sys.platform == 'win32' else ''))
        return [str(exe), '--worker']
    return [sys.executable, '-m', 'ungrave.gui.worker']


class Job:
    """A conversion run by `worker` in a new Python process (new glyph data is read there; it can be killed).
    `result()`: None while it runs, then the worker's dict (see `worker.run`)."""

    def __init__(self, **args):
        self.args = args
        self.q = queue.Queue()
        self.cancelled = False
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self.proc = subprocess.Popen(worker_command() + [json.dumps(args)],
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


def icon_path():
    """The application's icon (SVG)."""
    return pathlib.Path(__file__).with_name('icon.svg')


def main(argv=None):
    """`ungrave [score.pdf]`. Options (`--help`, `-o`...) are `ungrave-cli`'s: said, not run. Also `--version`,
    and `--smoke` (open the window and close it at once: a packaging test)."""
    argv = sys.argv[1:] if argv is None else argv
    if argv == ['--version']:
        from .. import __version__
        print(f"ungrave {__version__}")
        return 0
    smoke = argv == ['--smoke']
    if smoke:
        argv = []
    if len(argv) > 1 or any(a.startswith('-') for a in argv):
        import shlex
        print(CLI_HINT.format(args=' '.join(shlex.quote(a) for a in argv)), file=sys.stderr)
        return 2
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print(QT_MISSING, file=sys.stderr)
        return 1
    from PySide6.QtCore import QEvent, QObject, QTimer
    from PySide6.QtGui import QIcon
    from .window import App
    qapp = QApplication.instance() or QApplication([sys.argv[0]])
    qapp.setApplicationName('ungrave')
    qapp.setWindowIcon(QIcon(str(icon_path())))
    win = App(argv[0] if argv else None)

    class FileOpen(QObject):
        """macOS gives a file opened with the app (Finder's "Open with", a drop on its icon) as an event."""

        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.FileOpen and ev.file():
                win.open_pdf(ev.file())
                return True
            return False
    opener = FileOpen()
    qapp.installEventFilter(opener)
    win.show()
    if smoke:
        QTimer.singleShot(500, qapp.quit)
    return qapp.exec()


if __name__ == '__main__':
    raise SystemExit(main())
