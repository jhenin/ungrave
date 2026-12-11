"""The window of `ungrave` (Qt, through PySide6; see `app` for what needs no display).

- Header, two rows: the workflow (open a PDF or drop one on the window: it is converted at once, a `Job` in the
  worker process; the file; the two main buttons, Open in notation program and Save MusicXML), then the
  conversion's options (pages, source program, keep breaks; Convert again; Glyphs... for the glyph panel).
- Info bar (`guide`): what needs fixing, with its action (characters to teach, answers to try, a PDF that can't
  be read). Fixes stay in the background: their tabs are hidden until needed (`fix_tabs`).
- Proof: the proof PDF (each source page beside the rendering of the result, warnings marked) page by page;
  the warnings listed beside it: selecting one shows its place; clicking a marked place selects its warning.
  Ctrl+wheel zooms, dragging pans. Pages are rendered at the screen's pixel density.
- Unknown characters: the characters ungrave doesn't read (or reads in doubt), with their crops, a role and a value for
  each, written by `glyphs.Session` to the user's data folder; then Convert again.
- Diagnosis: why a PDF can't be read (`glyphs.diagnose`), and whether its font can be taught here.
- New versions (`updates`): asked once, on the second launch, whether to check; then GitHub's latest release at most
  once a day, in a thread; a newer one is a discreet link in the header (never the info bar). The About menu changes
  the choice.
"""
import pathlib
import queue
import tempfile
import threading
import time

from PySide6.QtCore import QByteArray, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QKeySequence, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QSizePolicy, QSplitter,
                               QStackedWidget, QStyle, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import app as A
from . import updates as U

TEACHABLE = ('near', 'new-family', 'names', 'family')


class PageView(QGraphicsView):
    """A rendered page, scrollable (wheel, or drag it with the mouse); Ctrl+wheel zooms (`on_zoom(factor)`); a click
    (released where it was pressed: not a drag) reports the page point."""

    def __init__(self, on_click, on_zoom, on_resize):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor('#7a7a7a'))
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.on_click, self.on_zoom, self.on_resize = on_click, on_zoom, on_resize
        self.zoom = 1.0
        self.item = None
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.pressed = None  # where the left button went down (view pixels)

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
        self.pressed = e.position() if e.button() == Qt.LeftButton else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self.pressed is None or e.button() != Qt.LeftButton:
            return
        moved = (e.position() - self.pressed).manhattanLength()
        self.pressed = None
        if moved <= 4 and self.item is not None:
            p = self.mapToScene(e.position().toPoint())
            self.on_click(p.x() / self.zoom, p.y() / self.zoom)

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

        self.info_actions = []   # the info bar's (label, function)
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self._header())
        cl.addWidget(self._infobar())
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self._check_tab()
        self._glyph_tab()
        self._diag_tab()
        self.body = QStackedWidget()
        self.body.addWidget(self._empty_page())
        self.body.addWidget(self.tabs)
        cl.addWidget(self.body, 1)
        self.setCentralWidget(central)
        self.fix_tabs(glyphs=False, diagnosis=False)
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
        self.settings['launches'] = self.settings.get('launches', 0) + 1
        if pdf:
            self.open_pdf(pdf)
        self.updates_at_start()

    # ---------- layout ----------

    def _header(self):
        """Two rows: the workflow (open, the file, the result's actions), then the conversion's options (secondary)."""
        from .. import BACKENDS
        st = self.style()
        head = QFrame()
        head.setObjectName('header')
        head.setStyleSheet('#header { border-bottom: 1px solid palette(mid); }')
        lay = QVBoxLayout(head)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        # row 1: open, the file, the result
        self.open_pdf_btn = QPushButton(st.standardIcon(QStyle.SP_DialogOpenButton), 'Open PDF...')
        self.open_pdf_btn.setToolTip('open a PDF score (Ctrl+O), or drop one on the window')
        self.open_pdf_btn.clicked.connect(self.open_dialog)
        QShortcut(QKeySequence.Open, self, self.open_dialog)
        self.name = QLabel('')
        f = self.name.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.15)
        self.name.setFont(f)
        self.name.setContentsMargins(10, 0, 10, 0)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name_full = ''
        # the two main buttons, alike: opening the result in a notation program is what most users want
        main_style = 'QPushButton { font-weight: bold; padding: 3px 12px; }'
        self.open_btn = QPushButton(st.standardIcon(QStyle.SP_ArrowForward), 'Open in notation program')
        self.open_btn.setToolTip('open the MusicXML in the program your system opens .mxl files with')
        self.open_btn.setStyleSheet(main_style)
        self.open_btn.clicked.connect(self.open_result)
        self.save_btn = QPushButton(st.standardIcon(QStyle.SP_DialogSaveButton), 'Save MusicXML...')
        self.save_btn.setDefault(True)
        self.save_btn.setStyleSheet(main_style)
        self.save_btn.clicked.connect(self.save)
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.addWidget(self.open_pdf_btn)
        row1.addWidget(self.name, 1)
        row1.addWidget(self.open_btn)
        row1.addWidget(self.save_btn)
        lay.addLayout(row1)
        # row 2: the options of a conversion (it runs as soon as a PDF is opened: these are for converting again)
        row = QWidget()
        f = row.font()
        f.setPointSizeF(f.pointSizeF() * 0.92)
        row.setFont(f)
        row2 = QHBoxLayout(row)
        row2.setContentsMargins(0, 0, 0, 0)

        def label(text):
            lb = QLabel(text)
            lb.setStyleSheet('color: palette(dark)')
            return lb
        self.first, self.last = QLineEdit(), QLineEdit()
        for e in (self.first, self.last):
            e.setFixedWidth(44)
            e.setPlaceholderText('all')
        self.source = QComboBox()
        self.source.addItems(['auto'] + sorted(BACKENDS))
        self.source.setCurrentText(self.settings.get('source', 'auto'))
        self.source.setToolTip('the program that made the PDF (auto: detected)')
        self.keepbreaks = QCheckBox('Keep breaks')
        self.keepbreaks.setChecked(self.settings.get('keep_breaks', False))
        self.keepbreaks.setToolTip("keep the source's system and page breaks (else the notation program lays the "
                                   "score out anew)")
        self.convert_btn = QPushButton('Convert again')
        self.convert_btn.setToolTip('convert with these options (a PDF is converted as soon as it is opened)')
        self.convert_btn.clicked.connect(self.convert)
        self.again_btn = self.convert_btn
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(110)
        self.progress.setVisible(False)
        self.cancel_btn = QPushButton('Cancel')
        self.cancel_btn.clicked.connect(self.cancel)
        self.cancel_btn.setVisible(False)
        self.survey_btn = QPushButton('Glyphs...')
        self.survey_btn.setFlat(True)
        self.survey_btn.setToolTip("the music font's characters ungrave doesn't read, to teach it (your own glyph data)")
        self.survey_btn.clicked.connect(lambda: self.survey(show=True))
        for w in (label('Pages'), self.first, label('to'), self.last, QLabel(' '), label('Source'), self.source,
                  QLabel(' '), self.keepbreaks, QLabel(' '), self.convert_btn, self.progress, self.cancel_btn):
            row2.addWidget(w)
        row2.addStretch(1)
        row2.addWidget(self._update_link())
        row2.addWidget(self.survey_btn)
        row2.addWidget(self._about_button())
        lay.addWidget(row)
        for b in (self.convert_btn, self.save_btn, self.open_btn, self.survey_btn):
            b.setEnabled(False)
        return head

    def _update_link(self):
        """'ungrave X.Y.Z is available': hidden unless a newer release was seen."""
        self.update_btn = QToolButton()
        self.update_btn.setAutoRaise(True)
        self.update_btn.setStyleSheet('QToolButton { color: palette(link); text-decoration: underline; }')
        self.update_btn.clicked.connect(self.how_to_update)
        self.update_btn.setVisible(False)
        return self.update_btn

    def _about_button(self):
        """The version, the update check (on/off, now), the download page, reporting a problem."""
        b = QToolButton()
        b.setText('About')
        b.setAutoRaise(True)
        b.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b)
        m.addAction(f'ungrave {U.current()}').setEnabled(False)
        m.addSeparator()
        self.check_act = m.addAction('Check for new versions at startup')
        self.check_act.setCheckable(True)
        self.check_act.setChecked(self.settings.get('update_check') is True)
        self.check_act.toggled.connect(lambda on: self.answer_updates(on, ask=False))
        self.check_now_act = m.addAction('Check now', lambda: self.check_updates(manual=True))
        if not U.can_check():
            for a in (self.check_act, self.check_now_act):
                a.setEnabled(False)
                a.setToolTip('a development build: no update check')
        m.addAction('Download page', lambda: QDesktopServices.openUrl(QUrl(U.DOWNLOAD_PAGE)))
        m.addAction('Report a problem', lambda: QDesktopServices.openUrl(QUrl(U.ISSUES)))
        b.setMenu(m)
        self.about_btn = b
        return b

    # ---------- new versions ----------

    def updates_at_start(self):
        """Ask once (second launch, the info bar free) whether to check; check when due; show a newer version seen."""
        if not U.can_check():
            return
        self.show_update_link()
        if 'update_check' not in self.settings and self.settings.get('launches', 0) >= 2 \
                and not self.info.isVisible() and self.pdf is None:
            self.guide('Check for new versions of ungrave when it starts? It asks GitHub at most once a day; '
                       'nothing else is sent.', [('Yes', lambda: self.answer_updates(True)),
                                                ('No', lambda: self.answer_updates(False))])
        elif U.due(self.settings, time.time()):
            self.check_updates()

    def answer_updates(self, on, ask=True):
        if self.settings.get('update_check') is on:
            return
        self.settings['update_check'] = on
        A.save_settings(self.settings)
        if ask:
            self.guide(None)
        self.check_act.setChecked(on)
        if on and U.due(self.settings, time.time()):
            self.check_updates()

    def check_updates(self, manual=False):
        if manual:
            self.status('Checking for a new version...')
        threading.Thread(target=lambda: self.q.put(('update', (U.fetch_latest(), manual))), daemon=True).start()

    def update_checked(self, latest, manual):
        if latest is not None:
            self.settings.update(update_last=time.time(), update_latest=latest)
            A.save_settings(self.settings)
        self.show_update_link()
        if manual:
            self.status('Could not reach GitHub to check for a new version.' if latest is None
                        else f'ungrave {latest} is available.' if U.newer(latest)
                        else f'ungrave {U.current()} is the latest version.')

    def show_update_link(self):
        latest = self.settings.get('update_latest')
        new = U.newer(latest)
        self.update_btn.setVisible(new)
        if new:
            self.update_btn.setText(f'ungrave {latest} is available')
            self.update_btn.setToolTip('how to update' if U.how_to_update()[0] == 'command' else U.DOWNLOAD_PAGE)

    def how_to_update(self):
        kind, what = U.how_to_update()
        if kind == 'url':
            QDesktopServices.openUrl(QUrl(what))
            return
        box = QMessageBox(self)
        box.setWindowTitle('Update ungrave')
        box.setText(f"ungrave {self.settings.get('update_latest')} is available. To update, run:\n\n    {what}\n\n"
                    "then start ungrave again.")
        copy = box.addButton('Copy the command', QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is copy:
            QApplication.clipboard().setText(what)

    def _infobar(self):
        """What to do next (characters to teach, answers to try, a PDF that can't be read): hidden when nothing."""
        self.info = QFrame()
        self.info.setObjectName('info')
        lay = QHBoxLayout(self.info)
        lay.setContentsMargins(10, 5, 6, 5)
        self.info_icon = QLabel()
        self.info_text = QLabel()
        self.info_text.setWordWrap(True)
        lay.addWidget(self.info_icon)
        lay.addWidget(self.info_text, 1)
        self.info_btns = []
        for k in range(2):
            b = QPushButton()
            b.clicked.connect(lambda _=False, k=k: self.info_actions[k][1]())
            self.info_btns.append(b)
            lay.addWidget(b)
        close = QToolButton()
        close.setText('\u00d7')
        close.setAutoRaise(True)
        close.setToolTip('hide')
        close.clicked.connect(lambda: self.guide(None))
        lay.addWidget(close)
        self.info.setVisible(False)
        return self.info

    def guide(self, text, actions=(), kind='info'):
        """Show `text` in the info bar with up to two buttons (label, function); None hides it. `kind`: 'info',
        'warning' or 'error' (colour and icon)."""
        self.info_actions = list(actions)[:2]
        if text is None:
            self.info.setVisible(False)
            return
        bg, icon = {'info': ('#e8f0fe', QStyle.SP_MessageBoxInformation),
                    'warning': ('#fff4ce', QStyle.SP_MessageBoxWarning),
                    'error': ('#fde7e9', QStyle.SP_MessageBoxCritical)}[kind]
        self.info.setStyleSheet(f'#info {{ background: {bg}; border-bottom: 1px solid palette(mid); }}'
                                '#info QLabel { color: black; }')
        self.info_icon.setPixmap(self.style().standardIcon(icon).pixmap(18, 18))
        self.info_text.setText(text)
        for k, b in enumerate(self.info_btns):
            b.setVisible(k < len(self.info_actions))
            if k < len(self.info_actions):
                b.setText(self.info_actions[k][0])
        self.info.setVisible(True)

    def _empty_page(self):
        """Before a PDF is opened: where to drop one."""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addStretch(2)
        big = QLabel('Drop a PDF score here')
        f = big.font()
        f.setPointSizeF(f.pointSizeF() * 2)
        big.setFont(f)
        big.setStyleSheet('color: palette(dark)')
        big.setAlignment(Qt.AlignCenter)
        lay.addWidget(big)
        sub = QLabel('ungrave reads the music a notation program drew in a PDF (not a scan) and writes MusicXML; '
                     'you check the result page by page beside the source.')
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet('color: palette(dark)')
        lay.addWidget(sub)
        b = QPushButton(self.style().standardIcon(QStyle.SP_DialogOpenButton), 'Open PDF...')
        b.clicked.connect(self.open_dialog)
        lay.addWidget(hbox(QLabel(''), b, QLabel(''), stretch=False), 0, Qt.AlignCenter)
        lay.addStretch(3)
        return page

    def fix_tabs(self, glyphs=None, diagnosis=None):
        """Show or hide the tabs for fixing (unknown characters, diagnosis): they appear only when needed."""
        if glyphs is not None:
            self.tabs.setTabVisible(self.tabs.indexOf(self.glyph_tab), glyphs)
        if diagnosis is not None:
            self.tabs.setTabVisible(self.tabs.indexOf(self.diag_tab), diagnosis)

    def set_name(self, text):
        self.name_full = text
        self.name.setToolTip(self.pdf or '')
        self.elide_name()

    def elide_name(self):
        w = max(40, self.name.width() - 20)
        self.name.setText(self.name.fontMetrics().elidedText(self.name_full, Qt.ElideMiddle, w))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.elide_name()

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
        self.saveproof_btn = QPushButton('Save proof...')
        self.saveproof_btn.setToolTip('save this side-by-side PDF')
        self.saveproof_btn.clicked.connect(self.save_proof)
        self.saveproof_btn.setEnabled(False)
        nav = hbox(prev, self.pagelabel, nxt, '   ', zoom_out, fit, zoom_in, '   ', hint)
        nav.layout().addWidget(self.saveproof_btn)
        lay.addWidget(nav)
        self.view = PageView(self.click_page, self.set_zoom, self.view_resized)
        lay.addWidget(self.view)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([320, 980])
        self.proof_tab = split
        self.tabs.addTab(split, 'Proof')

    def _glyph_tab(self):
        tab = QWidget()
        self.glyph_tab = tab
        lay = QVBoxLayout(tab)
        self.ginfo = QLabel('Convert a PDF: the glyphs ungrave does not read are listed here.')
        self.ginfo.setWordWrap(True)
        lay.addWidget(self.ginfo)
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
        # (a long help, articulation's, wraps instead of widening the window past the screen)
        self.valuehelp.setWordWrap(True)
        self.valuehelp.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row = hbox('Value ', self.valuebox, '  ', self.valuehelp, stretch=False)
        row.layout().setStretchFactor(self.valuehelp, 1)
        al.addWidget(row)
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
        self.diag_tab = tab
        lay = QVBoxLayout(tab)
        self.diagtext = QPlainTextEdit()
        self.diagtext.setReadOnly(True)
        self.diagtext.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.diagtext.setPlainText('When a PDF cannot be read, why, and what can be done about it, shows here.')
        lay.addWidget(self.diagtext)
        self.teach_btn = QPushButton('Teach ungrave this font...')
        self.teach_btn.clicked.connect(lambda: self.survey(show=True))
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
        self.set_name(pathlib.Path(self.pdf).name)
        self.setWindowTitle(f'ungrave: {pathlib.Path(self.pdf).name}')
        self.first.clear()
        self.last.clear()
        self.clear_result()
        self.clear_glyphs()
        self.fix_tabs(glyphs=False, diagnosis=False)
        self.guide(None)
        self.body.setCurrentWidget(self.tabs)
        self.tabs.setCurrentWidget(self.proof_tab)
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
        self.tabs.setTabText(self.tabs.indexOf(self.proof_tab), 'Proof')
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
        self.guide(None)
        self.runs += 1
        d = pathlib.Path(self.tmp.name)
        src = self.source.currentText()
        self.job = A.Job(pdf=self.pdf, dst=str(d / f'result{self.runs}.musicxml'),
                         proof=str(d / f'proof{self.runs}.pdf'), first=first, last=last,
                         source=None if src == 'auto' else src, breaks=self.keepbreaks.isChecked())
        self.busy(True, 'Converting...')

    def cancel(self):
        if self.job is not None:
            self.job.cancel()

    def busy(self, on, text=None):
        self.convert_btn.setEnabled(not on and bool(self.pdf))
        self.convert_btn.setVisible(not on)
        self.cancel_btn.setVisible(on)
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
                elif kind == 'update':
                    self.update_checked(*value)
                elif kind == 'error':
                    self.survey_btn.setEnabled(True)
                    self.status(value)
                    self.ginfo.setText(value)
                    self.guide(value, kind='error')
        except queue.Empty:
            pass

    def converted(self, res, args):
        self.result = res
        if not res['ok']:
            if res.get('unsupported'):
                self.show_diagnosis(res)
                self.status('This PDF could not be read.')
            else:
                first = res['error'].splitlines()[0]
                self.status(f"The conversion failed: {first}")
                self.guide('The conversion was cancelled.' if res['error'] == 'cancelled'
                           else f'The conversion failed: {first}', [('Convert again', self.convert)],
                           kind='info' if res['error'] == 'cancelled' else 'error')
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
        self.tabs.setTabText(self.tabs.indexOf(self.proof_tab),
                             f"Proof ({n} warning{'s' if n != 1 else ''})" if n else 'Proof: no warnings')
        self.tabs.setCurrentWidget(self.proof_tab)
        self.status(f"Converted: {len(self.proof)} page(s), {n} warning(s). Check the result beside the source, "
                    "then save it.")
        if res['unknown']:
            k = len(res['unknown'])
            self.guide(f"{k} kind{'s' if k != 1 else ''} of character in the music font {'were' if k != 1 else 'was'} "
                       "not read: they are missing from the result.", [('Teach them...', self.teach)], kind='warning')
            self.survey(show=False)
        else:
            self.guide(None)

    def show_diagnosis(self, res):
        step = res.get('step')
        why = {
            'rasterized': 'The music is an image (a scan, or a PDF printed as pictures): ungrave reads only the '
                          'vector drawing a notation program exports, so it cannot read this PDF.',
            'reencoded': 'Its music font was renumbered when the PDF was made (codes in order of use): the same '
                         'character means another symbol in each PDF, so it cannot be taught once for all. ungrave '
                         'then recognises its symbols by their shapes, but only for a font family it has seen: '
                         'converting a PDF of the same family (made another way, with readable codes) teaches it them; '
                         'then convert this one again.',
        }.get(step, '')
        self.diagtext.setPlainText(res['error'] + '\n\n' + (why + '\n\n' if why else '') + (res.get('diagnosis') or ''))
        self.teach_btn.setVisible(step in TEACHABLE)
        self.fix_tabs(diagnosis=True)
        self.tabs.setCurrentWidget(self.diag_tab)
        acts = [('Why?', lambda: self.tabs.setCurrentWidget(self.diag_tab))]
        if step in TEACHABLE:
            acts.append(('Teach this font...', lambda: self.survey(show=True)))
        self.guide('This PDF could not be read: ' + res['error'].splitlines()[0].split(': ', 1)[-1], acts,
                   kind='error')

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
        """The zoom that fits the page's width. Measured on the view without its scrollbars, leaving room for the
        vertical one only when the page will need it: from the viewport (narrower while the scrollbar shows), a
        page just too tall for the view alternated between the two widths (scrollbar on, smaller page, scrollbar
        off, wider page...)."""
        v = self.view
        w = v.width() - 2 * v.frameWidth() - 4
        h = v.height() - 2 * v.frameWidth()
        r = self.proof[self.page].rect
        z = w / r.width
        if r.height * z > h:
            z = (w - v.verticalScrollBar().sizeHint().width()) / r.width
        return max(0.2, z)

    def view_resized(self):
        """Fitting the width: render again (after a pause) when the fitting zoom changed."""
        if self.zoom is None and self.proof is not None and abs(self.fit() - self.view.zoom) > 1e-3:
            self.refit.start(80)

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
        self.tabs.setTabText(self.tabs.indexOf(self.glyph_tab), 'Unknown characters')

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

    def teach(self):
        """The glyph panel: shown at once when its survey is done, else when it is."""
        if self.session is not None:
            self.fix_tabs(glyphs=True)
            self.tabs.setCurrentWidget(self.glyph_tab)
        else:
            self.survey(show=True)

    def surveyed(self, s, show=True):
        self.survey_btn.setEnabled(True)
        self.session = s
        if s.path is None:
            self.ginfo.setText("These glyph tables can't be changed here (Encore's are in its module), or no music "
                               "font was found." + (f" Diagnosis: {s.dg.step}." if s.dg else ''))
            if show:
                self.fix_tabs(glyphs=True)
                self.tabs.setCurrentWidget(self.glyph_tab)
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
        self.tabs.setTabText(self.tabs.indexOf(self.glyph_tab), f'Unknown characters ({n})' if n else 'Unknown characters')
        if n or show:
            self.fix_tabs(glyphs=True)
        if show:
            self.tabs.setCurrentWidget(self.glyph_tab)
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
        self.answered()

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
        from ..glyphs import unwritable_why, writable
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
            self.gmsg.setText(f"Can't be recorded here: {unwritable_why(c)}. To add by hand: {line}")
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
        self.answered()
        self.next_char(1)

    def answered(self):
        self.guide('Your answers are saved in your glyph data: convert again to read the PDF with them.',
                   [('Convert again', self.convert)])

    def later_char(self):
        i, c = self.current()
        if c is None or not self.save_char_btn.isEnabled():
            return
        self.session.later(c)
        self.mark(i, 'later')
        self.answered()
        self.next_char(1)

    def use_name(self):
        i, c = self.current()
        row = self.names.currentRow()
        if c is None or row < 0:
            return
        c = self.chars[i] = self.session.name(c, self.cands[row][1])
        self.mark(i, f"= {self.cands[row][0]}")
        self.answered()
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
                             keep_breaks=self.keepbreaks.isChecked())
        self.settings.pop('geometry', None)
        A.save_settings(self.settings)
        if self.proof is not None:
            self.proof.close()
        try:
            self.tmp.cleanup()
        except OSError:
            pass
        super().closeEvent(e)
