"""The window of `ungrave-gui` (Qt, through PySide6; see `app` for what needs no display).

- Toolbar: open a PDF (or drop one on the window), pages, source program, no breaks; Convert (a `Job`: the worker process), Save, Open.
- Check: the proof PDF (each source page beside the rendering of the result, warnings marked) page by page;
  the warnings listed beside it: selecting one shows its place; clicking a marked place selects its warning.
  Ctrl+wheel zooms. Pages are rendered at the screen's pixel density.
- Glyphs: the characters ungrave doesn't read (or reads in doubt), with their crops, a role and a value for
  each, written by `glyphs.Session` to the user's data folder; then Convert again.
- Diagnosis: why a PDF can't be read (`glyphs.diagnose`), and whether its font can be taught here.
"""
import pathlib
import queue
import tempfile
import threading

from PySide6.QtCore import QByteArray, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFontDatabase, QKeySequence, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QSizePolicy, QSplitter,
                               QStyle, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import app as A

TEACHABLE = ('near', 'new-family', 'names', 'family')


class PageView(QGraphicsView):
    """A rendered page, scrollable; Ctrl+wheel zooms (`on_zoom(factor)`), a click reports the page point."""

    def __init__(self, on_click, on_zoom, on_resize):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor('#7a7a7a'))
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.on_click, self.on_zoom, self.on_resize = on_click, on_zoom, on_resize
        self.zoom = 1.0
        self.item = None

    def show_png(self, png, zoom, dpr):
        pix = QPixmap()
        pix.loadFromData(QByteArray(png), 'PNG')
        pix.setDevicePixelRatio(dpr)
        self.scene().clear()
        self.item = QGraphicsPixmapItem(pix)
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item)
        self.scene().setSceneRect(QRectF(0, 0, pix.width() / dpr, pix.height() / dpr))
        self.zoom = zoom

    def flash(self, box):
        """Frame a box (page points) and bring it into view."""
        for it in self.scene().items():
            if isinstance(it, QGraphicsRectItem):
                self.scene().removeItem(it)
        z = self.zoom
        x0, y0, x1, y1 = box
        r = QRectF(x0 * z - 6, y0 * z - 8, (x1 - x0) * z + 12, (y1 - y0) * z + 16)
        item = self.scene().addRect(r, QPen(QColor('#ff8c00'), 3))
        item.setZValue(1)
        self.ensureVisible(r, 60, 60)

    def mousePressEvent(self, e):
        p = self.mapToScene(e.position().toPoint())
        if self.item is not None:
            self.on_click(p.x() / self.zoom, p.y() / self.zoom)
        super().mousePressEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.on_zoom(1.25 if e.angleDelta().y() > 0 else 0.8)
        else:
            super().wheelEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.on_resize()


def hbox(*widgets, stretch=True):
    """A row of widgets (strings: labels), stretched at its end."""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        lay.addWidget(QLabel(x) if isinstance(x, str) else x)
    if stretch:
        lay.addStretch(1)
    return w


class App(QMainWindow):
    def __init__(self, pdf=None):
        super().__init__()
        self.setWindowTitle('ungrave')
        self.settings = A.load_settings()
        geo = self.settings.get('qt_geometry')
        if geo:
            self.restoreGeometry(QByteArray.fromHex(geo.encode()))
        else:
            self.resize(1300, 860)
        self.tmp = tempfile.TemporaryDirectory(prefix='ungrave-gui-')
        self.runs = 0
        self.pdf = None
        self.job = None
        self.result = None       # the worker's result of the last conversion
        self.xml = None          # its MusicXML file (temporary)
        self.proof = None        # its proof PDF (pymupdf document)
        self.first_page = 1
        self.page = 0
        self.zoom = None         # None: fit the width
        self.session = None      # glyphs.Session
        self.chars = []          # the glyph panel's characters
        self.state = {}          # index -> the answer given
        self.crops = {}          # index -> (PNG bytes, pixel ratio)
        self.cands = []
        self.q = queue.Queue()   # results of background threads, read by `poll`

        self._toolbar()
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.setCentralWidget(self.tabs)
        self._check_tab()
        self._glyph_tab()
        self._diag_tab()
        self.status('Open a PDF score made by a notation program, or drop one here.')
        self.setAcceptDrops(True)
        # (widgets that would take a drop themselves, as text or for their scene, leave it to the window)
        for w in (self.view, self.view.viewport(), self.first, self.last, self.diagtext, self.diagtext.viewport()):
            w.setAcceptDrops(False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self.refit = QTimer(self)
        self.refit.setSingleShot(True)
        self.refit.timeout.connect(self.render)
        if pdf:
            self.open_pdf(pdf)

    # ---------- layout ----------

    def _toolbar(self):
        from .. import BACKENDS
        tb = QToolBar('Main')
        tb.setMovable(False)
        self.addToolBar(tb)
        st = self.style()
        act = QAction(st.standardIcon(QStyle.SP_DialogOpenButton), 'Open PDF...', self)
        act.setShortcut(QKeySequence.Open)
        act.triggered.connect(self.open_dialog)
        tb.addAction(act)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.name = QLabel('(no file)')
        self.name.setMinimumWidth(220)
        self.name.setContentsMargins(6, 0, 12, 0)
        tb.addWidget(self.name)
        self.first, self.last = QLineEdit(), QLineEdit()
        for e in (self.first, self.last):
            e.setFixedWidth(44)
            e.setPlaceholderText('all')
        self.source = QComboBox()
        self.source.addItems(['auto'] + sorted(BACKENDS))
        self.source.setCurrentText(self.settings.get('source', 'auto'))
        self.source.setToolTip('the program that made the PDF (auto: detected)')
        self.nobreaks = QCheckBox('No breaks')
        self.nobreaks.setChecked(self.settings.get('no_breaks', False))
        self.nobreaks.setToolTip("leave out the source's system and page breaks (for a new layout)")
        tb.addWidget(hbox('Pages ', self.first, ' to ', self.last, '    Source ', self.source, '    ', self.nobreaks,
                          '  ', stretch=False))
        tb.addSeparator()
        self.convert_btn = QPushButton('Convert')
        self.convert_btn.clicked.connect(self.convert)
        self.cancel_btn = QPushButton('Cancel')
        self.cancel_btn.clicked.connect(self.cancel)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(90)
        self.progress.setVisible(False)
        tb.addWidget(hbox(' ', self.convert_btn, self.cancel_btn, self.progress, stretch=False))
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        self.save_btn = QPushButton(st.standardIcon(QStyle.SP_DialogSaveButton), 'Save MusicXML...')
        self.save_btn.clicked.connect(self.save)
        self.saveproof_btn = QPushButton('Save proof...')
        self.saveproof_btn.clicked.connect(self.save_proof)
        self.open_btn = QPushButton('Open result')
        self.open_btn.setToolTip('open the MusicXML in your notation program')
        self.open_btn.clicked.connect(self.open_result)
        tb.addWidget(hbox(self.save_btn, self.saveproof_btn, self.open_btn, stretch=False))
        for b in (self.convert_btn, self.cancel_btn, self.save_btn, self.saveproof_btn, self.open_btn):
            b.setEnabled(False)

    def _check_tab(self):
        split = QSplitter()
        self.wtree = QTreeWidget()
        self.wtree.setHeaderLabels(['Page', 'Warning'])
        self.wtree.setRootIsDecorated(False)
        self.wtree.setColumnWidth(0, 48)
        self.wtree.setWordWrap(True)
        self.wtree.setAlternatingRowColors(True)
        self.wtree.itemSelectionChanged.connect(self.show_warning)
        self.wtree.setMinimumWidth(240)
        split.addWidget(self.wtree)
        right = QWidget()
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        st = self.style()
        prev = QPushButton(st.standardIcon(QStyle.SP_ArrowBack), '')
        nxt = QPushButton(st.standardIcon(QStyle.SP_ArrowForward), '')
        prev.setToolTip('previous page (Page Up)')
        nxt.setToolTip('next page (Page Down)')
        prev.clicked.connect(lambda: self.goto(self.page - 1))
        nxt.clicked.connect(lambda: self.goto(self.page + 1))
        QShortcut(QKeySequence(Qt.Key_PageUp), self, lambda: self.goto(self.page - 1))
        QShortcut(QKeySequence(Qt.Key_PageDown), self, lambda: self.goto(self.page + 1))
        self.pagelabel = QLabel('')
        self.pagelabel.setMinimumWidth(110)
        self.pagelabel.setAlignment(Qt.AlignCenter)
        zoom_out, fit, zoom_in = QPushButton('−'), QPushButton('Fit'), QPushButton('+')
        zoom_out.setToolTip('zoom out (Ctrl+wheel)')
        zoom_in.setToolTip('zoom in (Ctrl+wheel)')
        for b in (zoom_out, zoom_in):
            b.setFixedWidth(32)
        zoom_out.clicked.connect(lambda: self.set_zoom(0.8))
        fit.clicked.connect(lambda: self.set_zoom(None))
        zoom_in.clicked.connect(lambda: self.set_zoom(1.25))
        hint = QLabel('left: the source, its warnings in red; right: the result as read')
        hint.setEnabled(False)
        lay.addWidget(hbox(prev, self.pagelabel, nxt, '   ', zoom_out, fit, zoom_in, '   ', hint))
        self.view = PageView(self.click_page, self.set_zoom, lambda: self.zoom is None and self.refit.start(80))
        lay.addWidget(self.view)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([360, 940])
        self.tabs.addTab(split, 'Side-by-side proof')

    def _glyph_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self.survey_btn = QPushButton('Look at the glyphs')
        self.survey_btn.clicked.connect(self.survey)
        self.survey_btn.setEnabled(False)
        self.again_btn = QPushButton('Convert again')
        self.again_btn.clicked.connect(self.convert)
        self.again_btn.setEnabled(False)
        self.ginfo = QLabel('Convert a PDF: the glyphs ungrave does not read are listed here.')
        self.ginfo.setWordWrap(True)
        top = hbox(self.survey_btn, self.again_btn, stretch=False)
        top.layout().addWidget(self.ginfo, 1)
        lay.addWidget(top)
        # a new font: its [font] section first
        self.fontbox = QGroupBox('A new music font')
        fl = QHBoxLayout(self.fontbox)
        self.fontname = QLabel('')
        fl.addWidget(self.fontname)
        self.encbox = QWidget()
        el = QHBoxLayout(self.encbox)
        el.setContentsMargins(12, 0, 12, 0)
        el.addWidget(QLabel('characters given as:'))
        self.encoding = QButtonGroup(self)
        for enc, label in (('unicode', 'unicode'), ('symbol', 'symbol (U+F000 + byte)'), ('glyph-names', 'glyph names')):
            rb = QRadioButton(label)
            rb.setProperty('value', enc)
            self.encoding.addButton(rb)
            el.addWidget(rb)
        fl.addWidget(self.encbox)
        from ..glyphs import PROGRAMS
        self.program = QComboBox()
        self.program.addItems(PROGRAMS)
        fl.addWidget(QLabel('drawn like scores of'))
        fl.addWidget(self.program)
        mk = QPushButton('Make it a family')
        mk.clicked.connect(self.make_family)
        fl.addWidget(mk)
        fl.addStretch(1)
        self.fontbox.setVisible(False)
        lay.addWidget(self.fontbox)
        split = QSplitter()
        self.gtree = QTreeWidget()
        self.gtree.setHeaderLabels(['Character', 'Times', 'Guess', 'Answer'])
        self.gtree.setRootIsDecorated(False)
        self.gtree.setAlternatingRowColors(True)
        self.gtree.setSelectionMode(QAbstractItemView.SingleSelection)
        for i, w in enumerate((150, 50, 150)):
            self.gtree.setColumnWidth(i, w)
        self.gtree.itemSelectionChanged.connect(self.show_char)
        self.gtree.setMinimumWidth(300)
        split.addWidget(self.gtree)
        right = QWidget()
        rl = QVBoxLayout(right)
        self.detail = QLabel('')
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rl.addWidget(self.detail)
        self.crop = QLabel('')
        self.crop.setFrameShape(QFrame.StyledPanel)
        self.crop.setMinimumHeight(60)
        self.crop.setStyleSheet('background: white')
        rl.addWidget(self.crop)
        # an unmapped glyph name: which SMuFL glyph it is
        self.namebox = QGroupBox('Its glyph name is not mapped: which SMuFL glyph is it?')
        nl = QVBoxLayout(self.namebox)
        self.names = QListWidget()
        self.names.setMaximumHeight(130)
        nl.addWidget(self.names)
        use, none = QPushButton('This one'), QPushButton('None of them')
        use.clicked.connect(self.use_name)
        none.clicked.connect(self.no_name)
        nl.addWidget(hbox(use, none))
        self.namebox.setVisible(False)
        rl.addWidget(self.namebox)
        # role and value
        self.answer = QGroupBox('What is it?')
        al = QVBoxLayout(self.answer)
        from ..glyphs import ROLE_KEYS
        grid = QWidget()
        gl = QGridLayout(grid)
        gl.setContentsMargins(0, 0, 0, 0)
        self.roles = QButtonGroup(self)
        for i, (_, role) in enumerate(ROLE_KEYS):
            rb = QRadioButton(role.replace('_', ' '))
            rb.setProperty('value', role)
            self.roles.addButton(rb)
            gl.addWidget(rb, i // 7, i % 7)
        self.roles.buttonClicked.connect(lambda _: self.role_changed())
        al.addWidget(grid)
        self.valuebox = QComboBox()
        self.valuebox.setMinimumWidth(280)
        self.valuehelp = QLabel('')
        self.valuehelp.setEnabled(False)
        al.addWidget(hbox('Value ', self.valuebox, '  ', self.valuehelp))
        self.save_char_btn = QPushButton('Save')
        self.save_char_btn.setToolTip('Enter')
        self.save_char_btn.clicked.connect(self.save_char)
        later, skip, back = QPushButton('Later'), QPushButton('Skip'), QPushButton('Back')
        later.setToolTip('a [todo] entry with ok = false, to complete by hand')
        later.clicked.connect(self.later_char)
        skip.clicked.connect(lambda: self.next_char(1))
        back.clicked.connect(lambda: self.next_char(-1))
        self.gmsg = QLabel('')
        self.gmsg.setStyleSheet('color: #b00020')
        self.gmsg.setWordWrap(True)
        al.addWidget(hbox(self.save_char_btn, later, skip, back))
        al.addWidget(self.gmsg)
        rl.addWidget(self.answer)
        rl.addStretch(1)
        for key in (Qt.Key_Return, Qt.Key_Enter):
            QShortcut(QKeySequence(key), right, self.save_char, context=Qt.WidgetWithChildrenShortcut)
            QShortcut(QKeySequence(key), self.gtree, self.save_char, context=Qt.WidgetShortcut)
        split.addWidget(right)
        split.setSizes([400, 900])
        lay.addWidget(split, 1)
        self.tabs.addTab(tab, 'Unknown characters')

    def _diag_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self.diagtext = QPlainTextEdit()
        self.diagtext.setReadOnly(True)
        self.diagtext.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.diagtext.setPlainText('When a PDF cannot be read, why, and what can be done about it, shows here.')
        lay.addWidget(self.diagtext)
        self.teach_btn = QPushButton('Teach ungrave this font (Unknown characters tab)')
        self.teach_btn.clicked.connect(self.survey)
        self.teach_btn.setVisible(False)
        lay.addWidget(hbox(self.teach_btn))
        self.tabs.addTab(tab, 'Diagnosis')

    def status(self, text):
        self.statusBar().showMessage(text)

    # ---------- files ----------

    @staticmethod
    def dropped_pdf(mime):
        """The local PDF file a drag carries (exactly one), or None."""
        urls = [u for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []
        if len(urls) == 1 and urls[0].toLocalFile().lower().endswith('.pdf'):
            return urls[0].toLocalFile()
        return None

    def dragEnterEvent(self, e):
        if self.dropped_pdf(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        pdf = self.dropped_pdf(e.mimeData())
        if pdf is None:
            e.ignore()
            return
        e.acceptProposedAction()
        if self.job is not None:
            self.status('A conversion is running: cancel it before opening another PDF.')
            return
        self.open_pdf(pdf)

    def open_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, 'Open a PDF score', self.settings.get('dir', ''),
                                           'PDF (*.pdf);;All files (*)')
        if p:
            self.open_pdf(p)

    def open_pdf(self, path):
        self.pdf = str(pathlib.Path(path).resolve())
        self.settings['dir'] = str(pathlib.Path(self.pdf).parent)
        self.name.setText(pathlib.Path(self.pdf).name)
        self.name.setToolTip(self.pdf)
        self.setWindowTitle(f'ungrave: {pathlib.Path(self.pdf).name}')
        self.first.clear()
        self.last.clear()
        self.clear_result()
        self.clear_glyphs()
        self.convert_btn.setEnabled(True)
        self.survey_btn.setEnabled(True)
        self.convert()

    def pages(self):
        """(first, last) from the page fields, None for empty ones; ValueError if not numbers."""
        a, b = self.first.text().strip(), self.last.text().strip()
        first = int(a) if a else None
        last = int(b) if b else (first if a and not b else None)
        return first, last

    def clear_result(self):
        self.result = self.xml = None
        if self.proof is not None:
            self.proof.close()
        self.proof = None
        self.wtree.clear()
        self.view.scene().clear()
        self.view.item = None
        self.pagelabel.setText('')
        for b in (self.save_btn, self.saveproof_btn, self.open_btn):
            b.setEnabled(False)

    # ---------- converting ----------

    def convert(self):
        if not self.pdf or self.job is not None:
            return
        try:
            first, last = self.pages()
        except ValueError:
            QMessageBox.warning(self, 'ungrave', 'Pages: numbers, e.g. 1 to 3 (empty: all).')
            return
        self.clear_result()
        self.runs += 1
        d = pathlib.Path(self.tmp.name)
        src = self.source.currentText()
        self.job = A.Job(pdf=self.pdf, dst=str(d / f'result{self.runs}.musicxml'),
                         proof=str(d / f'proof{self.runs}.pdf'), first=first, last=last,
                         source=None if src == 'auto' else src, breaks=not self.nobreaks.isChecked())
        self.busy(True, 'Converting...')

    def cancel(self):
        if self.job is not None:
            self.job.cancel()

    def busy(self, on, text=None):
        for b in (self.convert_btn, self.again_btn):
            b.setEnabled(not on and bool(self.pdf))
        self.cancel_btn.setEnabled(on and self.job is not None)
        self.progress.setVisible(on)
        if text:
            self.status(text)

    def poll(self):
        if self.job is not None:
            res = self.job.result()
            if res is not None:
                args = self.job.args
                self.job = None
                self.busy(False)
                self.converted(res, args)
        try:
            while True:
                kind, value = self.q.get_nowait()
                if kind == 'session':
                    self.surveyed(*value)
                elif kind == 'error':
                    self.survey_btn.setEnabled(True)
                    self.status(value)
                    self.ginfo.setText(value)
        except queue.Empty:
            pass

    def converted(self, res, args):
        self.result = res
        if not res['ok']:
            if res.get('unsupported'):
                self.show_diagnosis(res)
                self.status('This PDF could not be read: see the Diagnosis tab.')
            else:
                self.status(f"The conversion failed: {res['error'].splitlines()[0]}")
                if res['error'] != 'cancelled':
                    box = QMessageBox(QMessageBox.Critical, 'ungrave', 'The conversion failed.', parent=self)
                    box.setInformativeText(res['error'][:600])
                    if res.get('trace'):
                        box.setDetailedText(res['trace'])
                    box.exec()
            return
        import pymupdf
        self.xml = args['dst']
        self.proof = pymupdf.open(args['proof'])
        self.first_page = res['first']
        n = 0
        for i, w in enumerate(res['warnings']):
            if w['text'].startswith('header:'):
                continue
            n += 1
            item = QTreeWidgetItem([str(w['places'][0][0]) if w['places'] else '', w['text']])
            item.setData(0, Qt.UserRole, i)
            item.setToolTip(1, w['text'])
            self.wtree.addTopLevelItem(item)
        for b in (self.save_btn, self.saveproof_btn, self.open_btn):
            b.setEnabled(True)
        self.page = 0
        self.render()
        self.tabs.setCurrentIndex(0)
        msg = f"Converted: {len(self.proof)} page(s), {n} warning(s)."
        if res['unknown']:
            msg += f" {len(res['unknown'])} kind(s) of glyph not read: see the Unknown characters tab."
            self.survey(show=False)
        self.status(msg)

    def show_diagnosis(self, res):
        step = res.get('step')
        why = {
            'rasterized': 'The music is an image (a scan, or a PDF printed as pictures): ungrave reads only the '
                          'vector drawing a notation program exports, so it cannot read this PDF.',
            'reencoded': 'Its music font was renumbered when the PDF was made (codes in order of use): the same '
                         'character means another symbol in each PDF, so it cannot be taught once for all.',
        }.get(step, '')
        self.diagtext.setPlainText(res['error'] + '\n\n' + (why + '\n\n' if why else '') + (res.get('diagnosis') or ''))
        self.teach_btn.setVisible(step in TEACHABLE)
        self.tabs.setCurrentIndex(2)

    def save(self):
        from .. import ours
        from ..common import read_musicxml, save_musicxml
        start = str(pathlib.Path(self.pdf).with_suffix('.mxl'))
        p, _ = QFileDialog.getSaveFileName(self, 'Save the MusicXML', start,
                                           'Compressed MusicXML (*.mxl);;MusicXML (*.musicxml)')
        if not p:
            return
        if pathlib.Path(p).exists() and not ours(p) and QMessageBox.question(
                self, 'ungrave', f'{pathlib.Path(p).name} exists and was not written by ungrave (perhaps the '
                                 'MusicXML exported with the PDF). Replace it?') != QMessageBox.Yes:
            return
        save_musicxml(p, read_musicxml(self.xml))
        self.status(f'Wrote {p}')

    def save_proof(self):
        import shutil
        start = str(pathlib.Path(self.pdf).with_suffix('.proof.pdf'))
        p, _ = QFileDialog.getSaveFileName(self, 'Save the proof PDF', start, 'PDF (*.pdf)')
        if p:
            shutil.copyfile(self.proof.name, p)
            self.status(f'Wrote {p}')

    def open_result(self):
        from ..common import read_musicxml, save_musicxml
        p = pathlib.Path(self.tmp.name) / f'{pathlib.Path(self.pdf).stem}-{self.runs}.mxl'
        save_musicxml(p, read_musicxml(self.xml))
        try:
            A.open_path(p)
        except OSError as e:
            QMessageBox.warning(self, 'ungrave', f'No program opens {p.name}: {e}')

    # ---------- the proof ----------

    def goto(self, page):
        if self.proof is None or not 0 <= page < len(self.proof):
            return
        self.page = page
        self.render()

    def set_zoom(self, f):
        if self.proof is None:
            return
        self.zoom = None if f is None else min(8.0, max(0.2, (self.zoom or self.fit()) * f))
        self.render()

    def fit(self):
        return max(0.2, (self.view.viewport().width() - 4) / self.proof[self.page].rect.width)

    def render(self):
        if self.proof is None:
            return
        z = self.zoom or self.fit()
        dpr = self.devicePixelRatioF()
        self.view.show_png(A.png_bytes(self.proof[self.page], z * dpr), z, dpr)
        self.pagelabel.setText(f'page {self.page + self.first_page}  ({self.page + 1}/{len(self.proof)})')

    def show_warning(self):
        items = self.wtree.selectedItems()
        if not items or self.proof is None:
            return
        w = self.result['warnings'][items[0].data(0, Qt.UserRole)]
        self.status(w['text'])
        if not w['places']:
            return
        pg, box = w['places'][0]
        if pg - self.first_page != self.page:
            self.goto(pg - self.first_page)
        self.view.flash(box)

    def click_page(self, x, y):
        """Select the warning marked where the page was clicked."""
        if self.proof is None:
            return
        pg = self.page + self.first_page
        for k in range(self.wtree.topLevelItemCount()):
            item = self.wtree.topLevelItem(k)
            w = self.result['warnings'][item.data(0, Qt.UserRole)]
            if any(p == pg and x0 - 3 <= x <= x1 + 3 and y0 - 6 <= y <= y1 + 6 for p, (x0, y0, x1, y1) in w['places']):
                self.wtree.setCurrentItem(item)
                self.wtree.scrollToItem(item)
                return

    # ---------- glyphs ----------

    def clear_glyphs(self):
        self.session = None
        self.chars, self.state, self.crops = [], {}, {}
        self.gtree.clear()
        self.fontbox.setVisible(False)
        self.detail.setText('')
        self.crop.clear()
        self.namebox.setVisible(False)
        self.again_btn.setEnabled(False)

    def survey(self, show=True):
        if not self.pdf:
            return
        try:
            first, last = self.pages()
        except ValueError:
            first = last = None
        pages = range(first, (last or first) + 1) if first else None
        src = self.source.currentText()
        pdf = self.pdf
        self.clear_glyphs()
        self.ginfo.setText('Looking at the glyphs of every font (this takes a few seconds)...')
        self.survey_btn.setEnabled(False)

        def work():
            from ..glyphs import prepare
            try:
                self.q.put(('session', (prepare(pdf, pages, None if src == 'auto' else src, user=True), show)))
            except Exception as e:  # (shown, not raised in a thread)
                self.q.put(('error', f'The glyphs could not be surveyed: {type(e).__name__}: {e}'))
        threading.Thread(target=work, daemon=True).start()

    def surveyed(self, s, show=True):
        self.survey_btn.setEnabled(True)
        self.again_btn.setEnabled(bool(self.pdf) and self.job is None)
        self.session = s
        if s.path is None:
            self.ginfo.setText("These glyph tables can't be changed here (Encore's are in its module), or no music "
                               "font was found." + (f" Diagnosis: {s.dg.step}." if s.dg else ''))
            return
        self.chars = s.todo()
        if s.font_new:
            self.fontname.setText(f"<b>{s.dg.font}</b>: recognised by this name;")
            enc = s.settings.get('encoding')
            self.encbox.setVisible(enc is not None)
            for b in self.encoding.buttons():
                b.setChecked(b.property('value') == enc)
            self.program.setCurrentText(s.settings.get('program', 'generic'))
            self.fontbox.setVisible(True)
        doubts = {c.decoded for c, _, _ in s.doubts}
        for i, c in enumerate(self.chars):
            g = c.guess
            item = QTreeWidgetItem([c.label, str(c.count),
                                    '' if not g else f"{g[0]} {A.value_label(g[0], g[1])}".strip(),
                                    'in doubt' if c.decoded in doubts else ''])
            item.setData(0, Qt.UserRole, i)
            self.gtree.addTopLevelItem(item)
        n = len(self.chars)
        self.ginfo.setText((f"<b>{n} character(s) to define</b>, most frequent first" if n else
                            "Nothing to define: every glyph of the music fonts is read")
                           + f". Answers go to <code>{s.path}</code> (your own glyph data, read over ungrave's)."
                           + (" First make the font a family (above)." if s.font_new else '')
                           + " Then: <i>Convert again</i>.")
        if show:
            self.tabs.setCurrentIndex(1)
        if n:
            self.gtree.setCurrentItem(self.gtree.topLevelItem(0))

    def make_family(self):
        s = self.session
        settings = dict(s.settings, program=self.program.currentText())
        if 'encoding' in settings:
            b = self.encoding.checkedButton()
            settings['encoding'] = b.property('value') if b else settings['encoding']
        s.write_font(settings)
        s.font_new = False
        self.fontbox.setVisible(False)
        self.gmsg.setText(f'{s.path.stem} is now a font family: ungrave recognises {s.dg.font} by name.')

    def current(self):
        item = self.gtree.currentItem()
        if item is None:
            return None, None
        i = item.data(0, Qt.UserRole)
        return i, self.chars[i]

    def show_char(self):
        i, c = self.current()
        if c is None:
            return
        from ..glyphs import writable
        s = self.session
        o = c.occ[0]
        lines = [f"<b>{c.label}</b> &nbsp; {c.count} times, font {c.font}, first on page {o.page}"]
        if c.name:
            lines.append(f"glyph name: {c.name}")
        if c.smufl:
            lines.append(f"SMuFL: {c.smufl[0]} ({c.smufl[1]})")
        lines.append(f"drawn: {c.hint_text() or 'no staff nearby'}" + (f"; {c.ink_text()}" if c.ink_text() else ''))
        if c.role:
            lines.append(f"read now as: {c.role[0]} {A.value_label(c.role[0], c.role[1])} &nbsp;(in doubt)")
        if c.guess:
            lines.append(f"guess: <b>{c.guess[0]} {A.value_label(c.guess[0], c.guess[1])}</b> &nbsp;({c.guess[2]})")
        self.detail.setText('<br>'.join(lines))
        self.show_crop(i, c)
        self.gmsg.setText('')
        named = s.names_path is not None and c.decoded.startswith('<') and c.decoded.endswith('>')
        if named:
            from ..fonts import names
            self.cands = names.smufl_candidates(c.decoded[1:-1])
            self.names.clear()
            self.names.addItems([f"{sn}  ({d})" for sn, _, d in self.cands])
            if self.cands:
                self.names.setCurrentRow(0)
        self.namebox.setVisible(named)
        self.save_char_btn.setEnabled(writable(c) and not named)
        if not writable(c) and not named:
            from ..glyphs import Survey, snippet
            line = snippet(Survey(c.font, file=str(s.path), backend=s.sv.backend), [c]).strip()
            self.gmsg.setText(f"Can't be recorded here; to add by hand: {line}")
        g = c.guess
        self.set_role(g[0] if g else None, g[1] if g else None)

    def show_crop(self, i, c):
        if i not in self.crops:
            import pymupdf
            from ..glyphs import context_sheet
            p = pathlib.Path(self.tmp.name) / f'glyph{self.runs}-{i}.pdf'
            context_sheet(self.session.sv, str(p), [c])
            doc = pymupdf.open(p)
            dpr = self.devicePixelRatioF()
            self.crops[i] = (A.png_bytes(doc[0], 1.4 * dpr, pymupdf.Rect(15, 22, 800, 114)), dpr)
            doc.close()
        png, dpr = self.crops[i]
        pix = QPixmap()
        pix.loadFromData(QByteArray(png), 'PNG')
        pix.setDevicePixelRatio(dpr)
        self.crop.setPixmap(pix)

    def role(self):
        b = self.roles.checkedButton()
        return b.property('value') if b else ''

    def set_role(self, role, value=None):
        """Check the role's button (none: clear them) and show the value."""
        self.roles.setExclusive(False)
        for b in self.roles.buttons():
            b.setChecked(b.property('value') == role)
        self.roles.setExclusive(True)
        self.role_changed(value)

    def role_changed(self, value=None):
        role = self.role()
        self.valuebox.clear()
        if not role:
            self.valuebox.setEnabled(False)
            self.valuehelp.setText('')
            return
        opts = A.value_options(role)
        self.valuebox.setEnabled(role != 'blank')
        self.valuebox.setEditable(role not in ('symbol', 'blank'))
        self.valuebox.addItems(opts)
        text = A.value_label(role, value) if value is not None else (opts[0] if role == 'symbol' else '')
        if self.valuebox.isEditable():
            self.valuebox.lineEdit().setPlaceholderText('value')
            self.valuebox.setCurrentText(text)
        else:
            self.valuebox.setCurrentIndex(max(0, self.valuebox.findText(text)))
        self.valuehelp.setText(A.value_help(role))

    def mark(self, i, state):
        self.state[i] = state
        for k in range(self.gtree.topLevelItemCount()):
            item = self.gtree.topLevelItem(k)
            if item.data(0, Qt.UserRole) == i:
                item.setText(3, state)

    def next_char(self, d):
        i, _ = self.current()
        j = (i or 0) + d
        if 0 <= j < self.gtree.topLevelItemCount():
            self.gtree.setCurrentItem(self.gtree.topLevelItem(j))

    def save_char(self):
        i, c = self.current()
        if c is None or not self.save_char_btn.isEnabled():
            return
        if self.session.font_new:
            self.gmsg.setText('First make the font a family (above).')
            return
        role = self.role()
        if not role:
            self.gmsg.setText('Choose what it is.')
            return
        try:
            value = A.parse_value(role, self.valuebox.currentText())
        except ValueError as e:
            self.gmsg.setText(str(e))
            return
        self.session.record(c, role, value)
        self.mark(i, f"{role} {A.value_label(role, value)}".strip())
        self.next_char(1)

    def later_char(self):
        i, c = self.current()
        if c is None or not self.save_char_btn.isEnabled():
            return
        self.session.later(c)
        self.mark(i, 'later')
        self.next_char(1)

    def use_name(self):
        i, c = self.current()
        row = self.names.currentRow()
        if c is None or row < 0:
            return
        c = self.chars[i] = self.session.name(c, self.cands[row][1])
        self.mark(i, f"= {self.cands[row][0]}")
        if c.role:
            self.next_char(1)
        else:
            self.show_char()

    def no_name(self):
        self.next_char(1)

    # ---------- closing ----------

    def closeEvent(self, e):
        self.cancel()
        self.timer.stop()
        self.settings.update(qt_geometry=bytes(self.saveGeometry().toHex()).decode(), source=self.source.currentText(),
                             no_breaks=self.nobreaks.isChecked())
        self.settings.pop('geometry', None)
        A.save_settings(self.settings)
        if self.proof is not None:
            self.proof.close()
        try:
            self.tmp.cleanup()
        except OSError:
            pass
        super().closeEvent(e)
