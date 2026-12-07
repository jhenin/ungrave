"""The download page's screenshots (docs/screenshot-proof.webp, docs/screenshot-teach.webp), made with the window on
Qt's offscreen platform at twice its size: the proof of tests/Victoria.pdf (its one warning selected), and the
Unknown characters tab of tests/1.DixitDominus-RV595.pdf with Maestro's dynamic f taken out of a copy of the
tables (one character to teach). Scores in the public domain (CPDL), so that no living editor or composer is
shown for so little of their score. Needs ImageMagick's `convert` (WebP).

    .venv/bin/python scripts/screenshots.py [OUT_DIR]   (default docs/)
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix='ungrave-shots-'))
# (no user data, and the window's settings stay out of the user's own)
os.environ['UNGRAVE_DATA'] = str(TMP / 'fonts')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_SCALE_FACTOR', '2')

from ungrave.fonts import tables  # noqa: E402

DATA = TMP / 'data'
shutil.copytree(tables.DATA, DATA)
tab = DATA / 'maestro.toml'
tab.write_text(re.sub(r'^"f" = .*\n', '', tab.read_text(encoding='utf-8'), flags=re.M), encoding='utf-8')
tables.USER, tables.DATA = TMP / 'fonts', DATA
tables.clear()
os.environ['UNGRAVE_TABLES'] = str(DATA)  # (for the worker process)

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from ungrave.gui.window import App  # noqa: E402

qapp = QApplication([])


def pump(cond, t=180):
    t0 = time.time()
    while not cond() and time.time() - t0 < t:
        qapp.processEvents()
        time.sleep(0.05)


def idle(n=40):
    pump(lambda: False, n * 0.05)


def window(pdf, w, h, teach=False):
    app = App(str(pdf))
    app.resize(w, h)
    app.show()
    # (the glyph session opens only when a character is unknown)
    pump(lambda: app.job is None and app.result is not None and (app.session is not None or not teach), 600)
    idle()
    return app


def save(app, png, out, width):
    app.grab().save(str(png))
    subprocess.run(['convert', str(png), '-resize', f'{width}x', '-quality', '80', '-define', 'webp:method=6',
                    str(out)], check=True)
    print(out)


def main():
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'docs'
    app = window(ROOT / 'tests' / 'Victoria.pdf', 1200, 780)
    app.wtree.setCurrentItem(app.wtree.topLevelItem(0))
    idle()
    save(app, TMP / 'proof.png', out / 'screenshot-proof.webp', 2000)
    app.close()

    app = window(ROOT / 'tests' / '1.DixitDominus-RV595.pdf', 1445, 600, teach=True)
    app.info_btns[0].click()  # Teach them...
    pump(lambda: app.crops, 60)
    app.set_role('dynamic', 'f')  # (the answer, as the user gives it)
    for lab in app.findChildren(QLabel):  # (the user folder as on Linux, not this run's temporary one)
        lab.setText(lab.text().replace(str(TMP / 'fonts'), '~/.local/share/ungrave/fonts'))
    idle()
    save(app, TMP / 'teach.png', out / 'screenshot-teach.webp', 2200)
    app.close()
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == '__main__':
    main()
