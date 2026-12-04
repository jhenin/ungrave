"""The graphical interface (`ungrave.gui`): its worker process, the glyph panel's values, and the window itself
(Qt's offscreen platform: no display needed; skipped without PySide6)."""
import os

# (the user's own glyph data, read over the package's, must not change the results)
os.environ['UNGRAVE_DATA'] = ''
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).parent
VICTORIA = HERE / "Victoria.pdf"
DOWLAND = HERE / "Dowland_lachrimae_antiquae_Flow_my_tears_a_5.pdf"
R1918 = HERE / "1918wewillrememberthem.pdf"


def text_pdf(path):
    """A PDF with text and no music: one no backend reads."""
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "No music here")
    doc.save(str(path))
    return str(path)


def has_qt():
    try:
        import PySide6.QtWidgets  # noqa: F401
        return True
    except ImportError:
        return False


class TestValues(unittest.TestCase):
    def test_parse(self):
        from ungrave.gui import app
        self.assertEqual(app.parse_value("rest", "whole"), 4)
        self.assertEqual(app.parse_value("rest", "3/2"), "3/2")
        self.assertEqual(app.parse_value("time_symbol", "common time (C)"), (4, 4, "common"))
        self.assertEqual(app.parse_value("time_digit", "7"), 7)
        self.assertEqual(app.parse_value("dynamic", "sfz"), "sfz")
        self.assertEqual(app.parse_value("blank", "anything"), "")
        self.assertEqual(app.parse_value("symbol", app.value_options("symbol")[0]), "dot")
        self.assertEqual(app.parse_value("note", "half, stem down"), ("half", "down"))
        self.assertEqual(app.parse_value("note", "black up"), ("black", "up"))
        self.assertEqual(app.value_label("note", ("black", "up")), "black, stem up")
        for role, text in (("time_digit", "12"), ("dynamic", "loud"), ("notehead", "square"), ("symbol", "x"),
                           ("note", "black sideways")):
            with self.assertRaises(ValueError):
                app.parse_value(role, text)

    def test_labels(self):
        from ungrave.gui import app
        self.assertEqual(app.value_label("rest", "1/2"), "eighth")
        self.assertEqual(app.value_label("rest", 4), "whole")
        self.assertEqual(app.value_label("rest", "3/2"), "3/2")
        self.assertEqual(app.value_label("notehead", None), "")
        for role in ("rest", "dynamic", "blank", "symbol", "time_digit"):
            self.assertTrue(app.value_help(role))


class TestOutsideEnv(unittest.TestCase):
    def test_frozen_app_paths_removed(self):
        """A program opened from the frozen app (in an AppImage) gets the environment from before the app."""
        from unittest import mock
        from ungrave.gui import app
        m = '/tmp/.mount_X'
        i = m + '/usr/bin/_internal'
        env = {'APPDIR': m, 'APPIMAGE': '/a/u.AppImage', 'ARGV0': 'u', 'OWD': '/w', 'HOME': '/h',
               'LD_LIBRARY_PATH': i + ':/home/j/lib', 'LD_LIBRARY_PATH_ORIG': '/home/j/lib',
               'QT_PLUGIN_PATH': i + '/PySide6/Qt/plugins', 'QML2_IMPORT_PATH': i + '/qml',
               '_PYI_ARCHIVE_FILE': m + '/usr/bin/ungrave', 'XDG_DATA_DIRS': m + '/usr/share:/usr/share'}
        self.assertEqual(app.outside_env(env), env)  # (not frozen: unchanged)
        with mock.patch.object(sys, 'frozen', True, create=True), mock.patch.object(sys, '_MEIPASS', i, create=True):
            self.assertEqual(app.outside_env(env), {'HOME': '/h', 'LD_LIBRARY_PATH': '/home/j/lib',
                                                    'XDG_DATA_DIRS': '/usr/share'})


class TestWorker(unittest.TestCase):
    def run_worker(self, **args):
        out = subprocess.run([sys.executable, "-m", "ungrave.gui.worker", json.dumps(args)], capture_output=True,
                             text=True, check=True).stdout
        return json.loads(out.splitlines()[-1])

    @unittest.skipUnless(VICTORIA.exists(), "test score not present")
    def test_convert(self):
        # warnings located on their page (the proof shows the source page at its own size)
        with tempfile.TemporaryDirectory() as d:
            res = self.run_worker(pdf=str(VICTORIA), dst=f"{d}/v.musicxml", proof=f"{d}/v.pdf")
            self.assertTrue(res["ok"] and os.path.exists(f"{d}/v.pdf"))
        w = next(w for w in res["warnings"] if "m33" in w["text"])
        self.assertEqual(w["places"][0][0], 2)
        self.assertEqual(res["unknown"], [])

    def test_unsupported(self):
        with tempfile.TemporaryDirectory() as d:
            res = self.run_worker(pdf=text_pdf(f"{d}/t.pdf"), dst=f"{d}/t.musicxml")
        self.assertFalse(res["ok"])
        self.assertTrue(res["unsupported"])

    @unittest.skipUnless(DOWLAND.exists(), "test score not present")
    def test_read_by_shapes(self):
        # a renumbered music font read by its glyphs' shapes: its unmatched characters can't be taught by code
        with tempfile.TemporaryDirectory() as d:
            res = self.run_worker(pdf=str(DOWLAND), dst=f"{d}/d.musicxml")
        self.assertTrue(res["ok"])
        self.assertIn("read by its glyphs' shapes", res["warnings"][0]["text"])
        self.assertEqual(res["unknown"], [])


@unittest.skipUnless(R1918.exists() and has_qt(), "needs PySide6 and the test score")
class TestWindow(unittest.TestCase):
    def test_teach_and_convert_again(self):
        # convert, see the unknown glyph in the glyph panel, answer it, convert again: the glyph is read
        import shutil
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ungrave.fonts import tables
        from ungrave.gui.window import App
        qapp = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            d = str(pathlib.Path(tmp) / "fonts")  # (the window's settings go beside it, in tmp)
            # (the packaged tables without Capella's metronome glyph: one glyph to teach)
            data = pathlib.Path(tmp) / "data"
            shutil.copytree(tables.DATA, data)
            cap = data / "capella.toml"
            cap.write_text(re.sub(r'^"Ø" = .*\n', '', cap.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
            old, old_data, env = tables.USER, tables.DATA, os.environ.get("UNGRAVE_DATA")
            tables.USER, tables.DATA = pathlib.Path(d), data
            tables.clear()
            os.environ["UNGRAVE_DATA"] = d  # (for the worker process)
            os.environ["UNGRAVE_TABLES"] = str(data)
            app = App(str(R1918))
            try:
                def pump(cond, t=120):
                    t0 = time.time()
                    while not cond() and time.time() - t0 < t:
                        qapp.processEvents()
                        time.sleep(0.05)
                pump(lambda: app.job is None and app.result is not None and app.session is not None)
                self.assertEqual(app.result["unknown"], ["U+00D8"])
                self.assertEqual(len(app.chars), 1)
                # (the info bar offers to teach it; its tab, hidden until needed, shows the count)
                self.assertFalse(app.info.isHidden())
                self.assertEqual(app.info_btns[0].text(), "Teach them...")
                tabs = app.tabs
                self.assertTrue(tabs.isTabVisible(tabs.indexOf(app.glyph_tab)))
                self.assertEqual(tabs.tabText(tabs.indexOf(app.glyph_tab)), "Unknown characters (1)")
                self.assertFalse(tabs.isTabVisible(tabs.indexOf(app.diag_tab)))
                self.assertIs(tabs.currentWidget(), app.proof_tab)  # (checking comes first)
                app.info_btns[0].click()
                self.assertIs(tabs.currentWidget(), app.glyph_tab)
                app.wtree.setCurrentItem(app.wtree.topLevelItem(0))  # (a warning: its place is shown)
                qapp.processEvents()
                self.assertIsNotNone(app.view.item)
                app.set_role("blank")
                app.save_char()
                self.assertEqual(app.state, {0: "blank"})
                self.assertEqual(app.info_btns[0].text(), "Convert again")
                self.assertIn('chars = ["Ø"]', (pathlib.Path(d) / "capella.toml").read_text(encoding="utf-8"))
                app.result = None
                app.convert()
                pump(lambda: app.job is None and app.result is not None)
                self.assertEqual(app.result["unknown"], [])
                self.assertTrue(app.info.isHidden())
                self.assertTrue(app.save_btn.isEnabled())
            finally:
                app.close()
                tables.USER, tables.DATA = old, old_data
                os.environ["UNGRAVE_DATA"] = env if env is not None else ""
                del os.environ["UNGRAVE_TABLES"]
                tables.clear()


@unittest.skipUnless(VICTORIA.exists() and has_qt(), "needs PySide6 and the test score")
class TestDrop(unittest.TestCase):
    def test_drag_pans(self):
        # dragging the page scrolls it and selects nothing; a click without moving reports its page point
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QImage
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from ungrave.gui.window import PageView
        qapp = QApplication.instance() or QApplication([])
        clicks = []
        view = PageView(lambda x, y: clicks.append((x, y)), lambda f: None, lambda: None)
        view.resize(300, 300)
        img = QImage(1200, 1600, QImage.Format_RGB32)
        img.fill(0xffffff)
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        view.show_png(bytes(buf.data()), 2.0, 1.0)
        view.show()
        qapp.processEvents()
        vp = view.viewport()
        bar = view.verticalScrollBar()
        y0 = bar.value()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, QPoint(150, 200))
        QTest.mouseMove(vp, QPoint(150, 120))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(150, 60))
        qapp.processEvents()
        self.assertGreater(bar.value(), y0)
        self.assertEqual(clicks, [])
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, QPoint(100, 100))
        self.assertEqual(len(clicks), 1)
        p = view.mapToScene(QPoint(100, 100))
        self.assertAlmostEqual(clicks[0][0], p.x() / 2.0, places=3)
        view.close()

    def test_drop_pdf(self):
        # a PDF dropped on the window is opened (and converted); other files are refused
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDropEvent
        from PySide6.QtWidgets import QApplication
        from ungrave.fonts import tables
        from ungrave.gui.window import App
        qapp = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old = tables.USER
            tables.USER = pathlib.Path(tmp) / "fonts"
            app = App()
            try:
                def drag(path):
                    mime = QMimeData()
                    mime.setUrls([QUrl.fromLocalFile(str(path))])
                    enter = QDragEnterEvent(QPointF(50, 50), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                    qapp.sendEvent(app, enter)
                    drop = QDropEvent(QPointF(50, 50), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                    if enter.isAccepted():
                        qapp.sendEvent(app, drop)
                    return enter.isAccepted()
                # (an empty window: the drop page, no fix tabs, nothing to save)
                self.assertIsNot(app.body.currentWidget(), app.tabs)
                self.assertFalse(app.save_btn.isEnabled())
                for tab in (app.glyph_tab, app.diag_tab):
                    self.assertFalse(app.tabs.isTabVisible(app.tabs.indexOf(tab)))
                self.assertFalse(drag(HERE / "test_gui.py"))
                self.assertIsNone(app.pdf)
                self.assertTrue(drag(VICTORIA))
                self.assertEqual(app.pdf, str(VICTORIA.resolve()))
                self.assertIsNotNone(app.job)  # (the conversion started)
                self.assertIs(app.body.currentWidget(), app.tabs)
                self.assertTrue(app.cancel_btn.isVisibleTo(app) and not app.convert_btn.isVisibleTo(app))
            finally:
                app.cancel()
                app.close()
                tables.USER = old

    def test_unreadable(self):
        # a PDF that can't be read: the info bar says so and the Diagnosis tab appears; nothing to save
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ungrave.fonts import tables
        from ungrave.gui.window import App
        qapp = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            old = tables.USER
            tables.USER = pathlib.Path(tmp) / "fonts"
            app = App(text_pdf(pathlib.Path(tmp) / "t.pdf"))
            try:
                t0 = time.time()
                while (app.job is not None or app.result is None) and time.time() - t0 < 120:
                    qapp.processEvents()
                    time.sleep(0.05)
                self.assertFalse(app.result["ok"])
                self.assertFalse(app.info.isHidden())
                self.assertIn("could not be read", app.info_text.text())
                self.assertTrue(app.tabs.isTabVisible(app.tabs.indexOf(app.diag_tab)))
                self.assertIs(app.tabs.currentWidget(), app.diag_tab)
                self.assertFalse(app.tabs.isTabVisible(app.tabs.indexOf(app.glyph_tab)))
                self.assertFalse(app.save_btn.isEnabled())
            finally:
                app.close()
                tables.USER = old


if __name__ == "__main__":
    unittest.main()
