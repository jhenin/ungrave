"""The window of `ungrave-gui` (Tkinter; see `app` for what needs no display).

- Toolbar: open a PDF, pages, source program, no breaks; Convert (a `Job`: the worker process), Save as, Open.
- Check: the proof PDF (each source page beside the rendering of the result, warnings marked) page by page;
  the warnings listed beside it: selecting one shows its place; clicking a marked place selects its warning.
- Glyphs: the characters ungrave doesn't read (or reads in doubt), with their crops, a role and a value for
  each, written by `glyphs.Session` to the user's data folder; then Convert again.
- Diagnosis: why a PDF can't be read (`glyphs.diagnose`), and whether its font can be taught here.
"""
import pathlib
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import app as A

TEACHABLE = ('near', 'new-family', 'names', 'family')
PAD = 4


class App(tk.Tk):
    def __init__(self, pdf=None):
        super().__init__()
        from .. import BACKENDS
        self.title('ungrave')
        self.settings = A.load_settings()
        self.geometry(self.settings.get('geometry', '1300x860'))
        self.tmp = tempfile.TemporaryDirectory(prefix='ungrave-gui-')
        self.runs = 0
        self.pdf = None
        self.job = None
        self.result = None       # the worker's result of the last conversion
        self.xml = None          # its MusicXML file (temporary)
        self.proof = None        # its proof PDF (pymupdf document)
        self.page = 0
        self.zoom = None         # None: fit the width
        self.img = None
        self.session = None      # glyphs.Session
        self.chars = []          # the glyph panel's characters
        self.state = {}          # index -> 'saved' / 'later' / 'named'
        self.crops = {}          # index -> PhotoImage
        self.q = queue.Queue()   # results of background threads, read by `poll`

        self.first = tk.StringVar()
        self.last = tk.StringVar()
        self.source = tk.StringVar(value=self.settings.get('source', 'auto'))
        self.nobreaks = tk.BooleanVar(value=self.settings.get('no_breaks', False))
        self.status = tk.StringVar(value='Open a PDF score made by a notation program.')
        self._toolbar(['auto'] + sorted(BACKENDS))
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill='both', expand=True, padx=PAD, pady=PAD)
        self._check_tab()
        self._glyph_tab()
        self._diag_tab()
        ttk.Label(self, textvariable=self.status, anchor='w', relief='sunken').pack(fill='x', side='bottom')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Control-o>', lambda e: self.open_dialog())
        self.after(100, self.poll)
        if pdf:
            self.open_pdf(pdf)

    # ---------- layout ----------

    def _toolbar(self, sources):
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=PAD, pady=(PAD, 0))
        ttk.Button(bar, text='Open PDF...', command=self.open_dialog).pack(side='left')
        self.name = ttk.Label(bar, text='(no file)', width=34)
        self.name.pack(side='left', padx=PAD)
        ttk.Label(bar, text='Pages').pack(side='left')
        ttk.Entry(bar, textvariable=self.first, width=4).pack(side='left')
        ttk.Label(bar, text='to').pack(side='left')
        ttk.Entry(bar, textvariable=self.last, width=4).pack(side='left')
        ttk.Label(bar, text='  Source').pack(side='left')
        ttk.Combobox(bar, textvariable=self.source, values=sources, width=10, state='readonly').pack(side='left')
        ttk.Checkbutton(bar, text='No breaks', variable=self.nobreaks).pack(side='left', padx=PAD)
        self.convert_btn = ttk.Button(bar, text='Convert', command=self.convert, state='disabled')
        self.convert_btn.pack(side='left', padx=PAD)
        self.cancel_btn = ttk.Button(bar, text='Cancel', command=self.cancel, state='disabled')
        self.cancel_btn.pack(side='left')
        self.progress = ttk.Progressbar(bar, mode='indeterminate', length=90)
        self.progress.pack(side='left', padx=PAD)
        self.open_btn = ttk.Button(bar, text='Open result', command=self.open_result, state='disabled')
        self.open_btn.pack(side='right')
        self.saveproof_btn = ttk.Button(bar, text='Save proof...', command=self.save_proof, state='disabled')
        self.saveproof_btn.pack(side='right', padx=PAD)
        self.save_btn = ttk.Button(bar, text='Save MusicXML...', command=self.save, state='disabled')
        self.save_btn.pack(side='right')

    def _check_tab(self):
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text='Check')
        pane = ttk.PanedWindow(tab, orient='horizontal')
        pane.pack(fill='both', expand=True)
        left = ttk.Frame(pane)
        self.wtree = ttk.Treeview(left, columns=('page', 'text'), show='headings', selectmode='browse')
        self.wtree.heading('page', text='Page')
        self.wtree.heading('text', text='Warning')
        self.wtree.column('page', width=44, stretch=False, anchor='center')
        self.wtree.column('text', width=380)
        sb = ttk.Scrollbar(left, command=self.wtree.yview)
        self.wtree.configure(yscrollcommand=sb.set)
        self.wtree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.wtree.bind('<<TreeviewSelect>>', self.show_warning)
        pane.add(left, weight=1)
        right = ttk.Frame(pane)
        nav = ttk.Frame(right)
        nav.pack(fill='x')
        ttk.Button(nav, text='<', width=3, command=lambda: self.goto(self.page - 1)).pack(side='left')
        self.pagelabel = ttk.Label(nav, text='', width=12, anchor='center')
        self.pagelabel.pack(side='left')
        ttk.Button(nav, text='>', width=3, command=lambda: self.goto(self.page + 1)).pack(side='left')
        ttk.Button(nav, text='-', width=3, command=lambda: self.set_zoom(0.8)).pack(side='left', padx=(PAD * 2, 0))
        ttk.Button(nav, text='Fit', width=4, command=lambda: self.set_zoom(None)).pack(side='left')
        ttk.Button(nav, text='+', width=3, command=lambda: self.set_zoom(1.25)).pack(side='left')
        ttk.Label(nav, text='   left: the source, its warnings in red; right: the result as read').pack(side='left')
        box = ttk.Frame(right)
        box.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(box, background='#808080', highlightthickness=0)
        ys = ttk.Scrollbar(box, orient='vertical', command=self.canvas.yview)
        xs = ttk.Scrollbar(box, orient='horizontal', command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side='right', fill='y')
        xs.pack(side='bottom', fill='x')
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda e: self.zoom is None and self.render())
        self.canvas.bind('<Button-1>', self.click_page)
        for seq, d in (('<MouseWheel>', None), ('<Button-4>', -1), ('<Button-5>', 1)):
            self.canvas.bind(seq, lambda e, d=d: self.canvas.yview_scroll(d or (-1 if e.delta > 0 else 1), 'units'))
        pane.add(right, weight=3)

    def _glyph_tab(self):
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text='Glyphs')
        top = ttk.Frame(tab)
        top.pack(fill='x', pady=PAD)
        self.survey_btn = ttk.Button(top, text='Look at the glyphs', command=self.survey, state='disabled')
        self.survey_btn.pack(side='left')
        self.again_btn = ttk.Button(top, text='Convert again', command=self.convert, state='disabled')
        self.again_btn.pack(side='left', padx=PAD)
        self.ginfo = ttk.Label(top, text='Convert a PDF: the glyphs ungrave does not read are listed here.',
                               wraplength=900, justify='left')
        self.ginfo.pack(side='left', padx=PAD)
        # a new font: its [font] section first
        self.fontbox = ttk.LabelFrame(tab, text='A new music font')
        self.encoding = tk.StringVar()
        self.program = tk.StringVar()
        row = ttk.Frame(self.fontbox)
        row.pack(fill='x', padx=PAD, pady=PAD)
        self.fontname = ttk.Label(row, text='')
        self.fontname.pack(side='left')
        self.encbox = ttk.Frame(row)
        self.encbox.pack(side='left', padx=PAD * 3)
        ttk.Label(self.encbox, text='characters given as:').pack(side='left')
        for enc, label in (('unicode', 'unicode'), ('symbol', 'symbol (U+F000 + byte)'), ('glyph-names', 'glyph names')):
            ttk.Radiobutton(self.encbox, text=label, value=enc, variable=self.encoding).pack(side='left')
        ttk.Label(row, text='  drawn like scores of').pack(side='left')
        from ..glyphs import PROGRAMS
        ttk.Combobox(row, textvariable=self.program, values=PROGRAMS, width=11, state='readonly').pack(side='left')
        ttk.Button(row, text='Make it a family', command=self.make_family).pack(side='left', padx=PAD)
        pane = ttk.PanedWindow(tab, orient='horizontal')
        pane.pack(fill='both', expand=True)
        self.pane = pane
        left = ttk.Frame(pane)
        self.gtree = ttk.Treeview(left, columns=('char', 'count', 'guess', 'state'), show='headings',
                                  selectmode='browse')
        for col, text, w in (('char', 'Character', 150), ('count', 'Times', 50), ('guess', 'Guess', 150),
                             ('state', 'Answer', 120)):
            self.gtree.heading(col, text=text)
            self.gtree.column(col, width=w, stretch=col in ('char', 'guess'))
        sb = ttk.Scrollbar(left, command=self.gtree.yview)
        self.gtree.configure(yscrollcommand=sb.set)
        self.gtree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.gtree.bind('<<TreeviewSelect>>', lambda e: self.show_char())
        pane.add(left, weight=1)
        right = ttk.Frame(pane)
        self.detail = ttk.Label(right, text='', justify='left', anchor='nw', wraplength=900)
        self.detail.pack(fill='x', padx=PAD, pady=PAD)
        self.crop = ttk.Label(right)
        self.crop.pack(fill='x', padx=PAD)
        # an unmapped glyph name: which SMuFL glyph it is
        self.namebox = ttk.LabelFrame(right, text='Its glyph name is not mapped: which SMuFL glyph is it?')
        self.names = tk.Listbox(self.namebox, height=6, exportselection=False)
        self.names.pack(fill='x', padx=PAD, pady=PAD)
        nb = ttk.Frame(self.namebox)
        nb.pack(fill='x')
        ttk.Button(nb, text='This one', command=self.use_name).pack(side='left', padx=PAD)
        ttk.Button(nb, text='None of them', command=self.no_name).pack(side='left')
        # role and value
        self.answer = ttk.LabelFrame(right, text='What is it?')
        self.answer.pack(fill='x', padx=PAD, pady=PAD)
        from ..glyphs import ROLE_KEYS
        self.role = tk.StringVar()
        self.value = tk.StringVar()
        rf = ttk.Frame(self.answer)
        rf.pack(fill='x', padx=PAD, pady=PAD)
        for i, (_, role) in enumerate(ROLE_KEYS):
            ttk.Radiobutton(rf, text=role.replace('_', ' '), value=role, variable=self.role,
                            command=self.role_changed).grid(row=i // 7, column=i % 7, sticky='w', padx=2)
        vf = ttk.Frame(self.answer)
        vf.pack(fill='x', padx=PAD, pady=PAD)
        ttk.Label(vf, text='Value').pack(side='left')
        self.valuebox = ttk.Combobox(vf, textvariable=self.value, width=34)
        self.valuebox.pack(side='left', padx=PAD)
        self.valuehelp = ttk.Label(vf, text='', foreground='#555')
        self.valuehelp.pack(side='left')
        bf = ttk.Frame(self.answer)
        bf.pack(fill='x', padx=PAD, pady=PAD)
        self.save_char_btn = ttk.Button(bf, text='Save (Enter)', command=self.save_char)
        self.save_char_btn.pack(side='left')
        ttk.Button(bf, text='Later', command=self.later_char).pack(side='left', padx=PAD)
        ttk.Button(bf, text='Skip', command=lambda: self.next_char(1)).pack(side='left')
        ttk.Button(bf, text='Back', command=lambda: self.next_char(-1)).pack(side='left', padx=PAD)
        self.gmsg = ttk.Label(bf, text='', foreground='#a00')
        self.gmsg.pack(side='left', padx=PAD)
        self.valuebox.bind('<Return>', lambda e: self.save_char())
        self.gtree.bind('<Return>', lambda e: self.save_char())
        pane.add(right, weight=3)

    def _diag_tab(self):
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text='Diagnosis')
        self.diagtext = tk.Text(tab, wrap='word', height=20, relief='flat', padx=8, pady=8)
        self.diagtext.pack(fill='both', expand=True)
        self.diagtext.insert('1.0', 'When a PDF cannot be read, why, and what can be done about it, shows here.')
        self.diagtext.configure(state='disabled')
        self.teach_btn = ttk.Button(tab, text='Teach ungrave this font (Glyphs tab)', command=self.survey)

    # ---------- files ----------

    def open_dialog(self):
        p = filedialog.askopenfilename(title='Open a PDF score', initialdir=self.settings.get('dir'),
                                       filetypes=[('PDF', '*.pdf'), ('All files', '*')])
        if p:
            self.open_pdf(p)

    def open_pdf(self, path):
        self.pdf = str(pathlib.Path(path).resolve())
        self.settings['dir'] = str(pathlib.Path(self.pdf).parent)
        self.name.configure(text=pathlib.Path(self.pdf).name)
        self.title(f'ungrave: {pathlib.Path(self.pdf).name}')
        self.first.set('')
        self.last.set('')
        self.clear_result()
        self.clear_glyphs()
        for b in (self.convert_btn, self.survey_btn):
            b.configure(state='normal')
        self.convert()

    def pages(self):
        """(first, last) from the page fields, None for empty ones; ValueError if not numbers."""
        a, b = self.first.get().strip(), self.last.get().strip()
        first = int(a) if a else None
        last = int(b) if b else (first if a and not b else None)
        return first, last

    def clear_result(self):
        self.result = self.xml = None
        if self.proof is not None:
            self.proof.close()
        self.proof = None
        self.wtree.delete(*self.wtree.get_children())
        self.canvas.delete('all')
        self.pagelabel.configure(text='')
        for b in (self.save_btn, self.saveproof_btn, self.open_btn):
            b.configure(state='disabled')

    # ---------- converting ----------

    def convert(self):
        if not self.pdf or self.job is not None:
            return
        try:
            first, last = self.pages()
        except ValueError:
            messagebox.showerror('ungrave', 'Pages: numbers, e.g. 1 to 3 (empty: all).')
            return
        self.clear_result()
        self.runs += 1
        d = pathlib.Path(self.tmp.name)
        src = self.source.get()
        self.job = A.Job(pdf=self.pdf, dst=str(d / f'result{self.runs}.musicxml'),
                         proof=str(d / f'proof{self.runs}.pdf'), first=first, last=last,
                         source=None if src == 'auto' else src, breaks=not self.nobreaks.get())
        self.busy(True, 'Converting...')

    def cancel(self):
        if self.job is not None:
            self.job.cancel()

    def busy(self, on, text=None):
        for b in (self.convert_btn, self.again_btn):
            b.configure(state='disabled' if on else ('normal' if self.pdf else 'disabled'))
        self.cancel_btn.configure(state='normal' if on and self.job is not None else 'disabled')
        if on:
            self.progress.start(12)
        else:
            self.progress.stop()
        if text:
            self.status.set(text)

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
                    self.busy(False, value)
                    self.ginfo.configure(text=value)
        except queue.Empty:
            pass
        self.after(100, self.poll)

    def converted(self, res, args):
        self.result = res
        if not res['ok']:
            if res.get('unsupported'):
                self.show_diagnosis(res)
                self.status.set('This PDF could not be read: see the Diagnosis tab.')
            else:
                self.status.set(f"The conversion failed: {res['error'].splitlines()[0]}")
                if res['error'] != 'cancelled':
                    messagebox.showerror('ungrave', res['error'] + ('\n\n' + res['trace'][-1500:]
                                                                    if res.get('trace') else ''))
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
            page = w['places'][0][0] if w['places'] else ''
            self.wtree.insert('', 'end', iid=str(i), values=(page, w['text']))
        for b in (self.save_btn, self.saveproof_btn, self.open_btn):
            b.configure(state='normal')
        self.page = 0
        self.render()
        self.tabs.select(0)
        msg = f"Converted: {len(self.proof)} page(s), {n} warning(s)."
        if res['unknown']:
            msg += f" {len(res['unknown'])} kind(s) of glyph not read: see the Glyphs tab."
            self.survey(show=False)
        self.status.set(msg)

    def show_diagnosis(self, res):
        self.diagtext.configure(state='normal')
        self.diagtext.delete('1.0', 'end')
        step = res.get('step')
        why = {
            'rasterized': 'The music is an image (a scan, or a PDF printed as pictures): ungrave reads only the '
                          'vector drawing a notation program exports, so it cannot read this PDF.',
            'reencoded': 'Its music font was renumbered when the PDF was made (codes in order of use): the same '
                         'character means another symbol in each PDF, so it cannot be taught once for all.',
        }.get(step, '')
        self.diagtext.insert('1.0', res['error'] + '\n\n' + (why + '\n\n' if why else '') + (res.get('diagnosis') or ''))
        self.diagtext.configure(state='disabled')
        if step in TEACHABLE:
            self.teach_btn.pack(pady=PAD)
        else:
            self.teach_btn.pack_forget()
        self.tabs.select(2)

    def save(self):
        from .. import ours
        from ..common import read_musicxml, save_musicxml
        stem = pathlib.Path(self.pdf).stem
        p = filedialog.asksaveasfilename(title='Save the MusicXML', initialdir=str(pathlib.Path(self.pdf).parent),
                                         initialfile=stem + '.mxl', defaultextension='.mxl',
                                         filetypes=[('Compressed MusicXML', '*.mxl'), ('MusicXML', '*.musicxml')])
        if not p:
            return
        if pathlib.Path(p).exists() and not ours(p) and not messagebox.askyesno(
                'ungrave', f'{pathlib.Path(p).name} exists and was not written by ungrave (perhaps the MusicXML '
                           'exported with the PDF). Replace it?', icon='warning'):
            return
        save_musicxml(p, read_musicxml(self.xml))
        self.status.set(f'Wrote {p}')

    def save_proof(self):
        import shutil
        stem = pathlib.Path(self.pdf).stem
        p = filedialog.asksaveasfilename(title='Save the proof PDF', initialdir=str(pathlib.Path(self.pdf).parent),
                                         initialfile=stem + '.proof.pdf', defaultextension='.pdf',
                                         filetypes=[('PDF', '*.pdf')])
        if p:
            shutil.copyfile(self.proof.name, p)
            self.status.set(f'Wrote {p}')

    def open_result(self):
        from ..common import read_musicxml, save_musicxml
        p = pathlib.Path(self.tmp.name) / f'{pathlib.Path(self.pdf).stem}-{self.runs}.mxl'
        save_musicxml(p, read_musicxml(self.xml))
        try:
            A.open_path(p)
        except OSError as e:
            messagebox.showerror('ungrave', f'No program opens {p.name}: {e}')

    # ---------- the proof ----------

    def goto(self, page):
        if self.proof is None or not 0 <= page < len(self.proof):
            return
        self.page = page
        self.render()

    def set_zoom(self, f):
        if self.proof is None:
            return
        self.zoom = None if f is None else (self.zoom or self.fit()) * f
        self.render()

    def fit(self):
        return max(0.2, (self.canvas.winfo_width() - 4) / self.proof[self.page].rect.width)

    def render(self):
        if self.proof is None:
            return
        page = self.proof[self.page]
        z = self.zoom or self.fit()
        self.img = tk.PhotoImage(data=A.png_data(page, z))
        self.canvas.delete('all')
        self.canvas.create_image(0, 0, image=self.img, anchor='nw')
        self.canvas.configure(scrollregion=(0, 0, self.img.width(), self.img.height()))
        self.pagelabel.configure(text=f'page {self.page + self.first_page} '
                                      f'({self.page + 1}/{len(self.proof)})')
        self.shown_zoom = z

    def show_warning(self, _=None):
        sel = self.wtree.selection()
        if not sel or self.proof is None:
            return
        w = self.result['warnings'][int(sel[0])]
        self.status.set(w['text'])
        if not w['places']:
            return
        pg, box = w['places'][0]
        if pg - self.first_page != self.page:
            self.goto(pg - self.first_page)
        z = self.shown_zoom
        x0, y0, x1, y1 = box
        self.canvas.delete('flash')
        self.canvas.create_rectangle(x0 * z - 6, y0 * z - 8, x1 * z + 6, y1 * z + 8, outline='#ff8c00', width=3,
                                     tags='flash')
        h, w_ = max(1, self.img.height()), max(1, self.img.width())
        self.canvas.yview_moveto(max(0, (y0 * z - 60) / h))
        self.canvas.xview_moveto(max(0, (x0 * z - 60) / w_))

    def click_page(self, e):
        """Select the warning marked where the page was clicked."""
        if self.proof is None:
            return
        z = self.shown_zoom
        x, y = self.canvas.canvasx(e.x) / z, self.canvas.canvasy(e.y) / z
        pg = self.page + self.first_page
        for i, w in enumerate(self.result['warnings']):
            for p, (x0, y0, x1, y1) in w['places']:
                if p == pg and x0 - 3 <= x <= x1 + 3 and y0 - 6 <= y <= y1 + 6:
                    self.wtree.selection_set(str(i))
                    self.wtree.see(str(i))
                    return

    # ---------- glyphs ----------

    def clear_glyphs(self):
        self.session = None
        self.chars, self.state, self.crops = [], {}, {}
        self.gtree.delete(*self.gtree.get_children())
        self.fontbox.pack_forget()
        self.detail.configure(text='')
        self.crop.configure(image='')
        self.namebox.pack_forget()
        self.again_btn.configure(state='disabled')

    def survey(self, show=True):
        if not self.pdf:
            return
        try:
            first, last = self.pages()
        except ValueError:
            first = last = None
        pages = range(first, (last or first) + 1) if first else None
        src = self.source.get()
        pdf = self.pdf
        self.clear_glyphs()
        self.ginfo.configure(text='Looking at the glyphs of every font (this takes a few seconds)...')
        self.survey_btn.configure(state='disabled')

        def work():
            from ..glyphs import prepare
            try:
                self.q.put(('session', (prepare(pdf, pages, None if src == 'auto' else src, user=True), show)))
            except Exception as e:  # (shown, not raised in a thread)
                self.q.put(('error', f'The glyphs could not be surveyed: {type(e).__name__}: {e}'))
        threading.Thread(target=work, daemon=True).start()

    def surveyed(self, s, show=True):
        self.survey_btn.configure(state='normal')
        self.again_btn.configure(state='normal' if self.pdf else 'disabled')
        self.session = s
        if s.path is None:
            self.ginfo.configure(text="These glyph tables can't be changed here (Encore's are in its module), or no "
                                      "music font was found." + (f" Diagnosis: {s.dg.step}." if s.dg else ''))
            return
        self.chars = s.todo()
        if s.font_new:
            self.fontname.configure(text=f"{s.dg.font}: recognised by this name;")
            self.encoding.set(s.settings.get('encoding', ''))
            if 'encoding' in s.settings:
                self.encbox.pack(side='left', padx=PAD * 3)
            else:
                self.encbox.pack_forget()
            self.program.set(s.settings.get('program', 'generic'))
            self.fontbox.pack(fill='x', padx=PAD, pady=PAD, before=self.pane)
        doubts = {c.decoded for c, _, _ in s.doubts}
        for i, c in enumerate(self.chars):
            g = c.guess
            self.gtree.insert('', 'end', iid=str(i), values=(
                c.label, c.count, '' if not g else f"{g[0]} {A.value_label(g[0], g[1])}".strip(),
                'in doubt' if c.decoded in doubts else ''))
        n = len(self.chars)
        self.ginfo.configure(text=(f"{n} character(s) to define, most frequent first" if n else
                                   "Nothing to define: every glyph of the music fonts is read")
                             + f". Answers go to {s.path} (your own glyph data, read over ungrave's)."
                             + (" First make the font a family (above)." if s.font_new else '')
                             + " Then: Convert again.")
        if show:
            self.tabs.select(1)
        if n:
            self.gtree.selection_set('0')
            self.gtree.focus('0')

    def make_family(self):
        s = self.session
        settings = dict(s.settings, program=self.program.get())
        if 'encoding' in settings:
            settings['encoding'] = self.encoding.get()
        s.write_font(settings)
        s.font_new = False
        self.fontbox.pack_forget()
        self.gmsg.configure(text=f'{s.path.stem} is now a font family: ungrave recognises {s.dg.font} by name.')

    def current(self):
        sel = self.gtree.selection()
        return (int(sel[0]), self.chars[int(sel[0])]) if sel else (None, None)

    def show_char(self):
        i, c = self.current()
        if c is None:
            return
        from ..glyphs import writable
        s = self.session
        o = c.occ[0]
        lines = [f"{c.label}   {c.count} times, font {c.font}, first on page {o.page}"]
        if c.name:
            lines.append(f"glyph name: {c.name}")
        if c.smufl:
            lines.append(f"SMuFL: {c.smufl[0]} ({c.smufl[1]})")
        lines.append(f"drawn: {c.hint_text() or 'no staff nearby'}" + (f"; {c.ink_text()}" if c.ink_text() else ''))
        if c.role:
            lines.append(f"read now as: {c.role[0]} {A.value_label(c.role[0], c.role[1])}  (in doubt)")
        if c.guess:
            lines.append(f"guess: {c.guess[0]} {A.value_label(c.guess[0], c.guess[1])}  ({c.guess[2]})")
        self.detail.configure(text='\n'.join(lines))
        self.show_crop(i, c)
        self.gmsg.configure(text='')
        named = s.names_path is not None and c.decoded.startswith('<') and c.decoded.endswith('>')
        if named:
            from ..fonts import names
            self.cands = names.smufl_candidates(c.decoded[1:-1])
            self.names.delete(0, 'end')
            for sn, _, d in self.cands:
                self.names.insert('end', f"{sn}  ({d})")
            if self.cands:
                self.names.selection_set(0)
            self.namebox.pack(fill='x', padx=PAD, pady=PAD, before=self.answer)
        else:
            self.namebox.pack_forget()
        ok = writable(c) and not named
        self.save_char_btn.configure(state='normal' if ok else 'disabled')
        if not writable(c) and not named:
            from ..glyphs import Survey, snippet
            line = snippet(Survey(c.font, file=str(s.path), backend=s.sv.backend), [c]).strip()
            self.gmsg.configure(text=f"Can't be recorded here; to add by hand: {line}")
        g = c.guess
        self.role.set(g[0] if g else '')
        self.role_changed(g[1] if g else None)

    def show_crop(self, i, c):
        if i not in self.crops:
            import pymupdf
            from ..glyphs import context_sheet
            p = pathlib.Path(self.tmp.name) / f'glyph{self.runs}-{i}.pdf'
            context_sheet(self.session.sv, str(p), [c])
            doc = pymupdf.open(p)
            self.crops[i] = tk.PhotoImage(data=A.png_data(doc[0], 1.25, pymupdf.Rect(15, 22, 800, 114)))
            doc.close()
        self.crop.configure(image=self.crops[i])

    def role_changed(self, value=None):
        role = self.role.get()
        if not role:
            self.valuebox.configure(values=[])
            self.value.set('')
            self.valuehelp.configure(text='')
            return
        opts = A.value_options(role)
        self.valuebox.configure(values=opts, state='disabled' if role == 'blank' else
                                ('readonly' if role == 'symbol' else 'normal'))
        self.value.set(A.value_label(role, value) if value is not None else (opts[0] if role == 'symbol' else ''))
        self.valuehelp.configure(text=A.value_help(role))

    def mark(self, i, state):
        self.state[i] = state
        vals = list(self.gtree.item(str(i), 'values'))
        vals[3] = state
        self.gtree.item(str(i), values=vals)

    def next_char(self, d):
        i, _ = self.current()
        j = (i or 0) + d
        if 0 <= j < len(self.chars):
            self.gtree.selection_set(str(j))
            self.gtree.focus(str(j))
            self.gtree.see(str(j))

    def save_char(self):
        i, c = self.current()
        if c is None or str(self.save_char_btn.cget('state')) == 'disabled':
            return
        if self.session.font_new:
            self.gmsg.configure(text='First make the font a family (above).')
            return
        role = self.role.get()
        if not role:
            self.gmsg.configure(text='Choose what it is.')
            return
        try:
            value = A.parse_value(role, self.value.get())
        except ValueError as e:
            self.gmsg.configure(text=str(e))
            return
        self.session.record(c, role, value)
        self.mark(i, f"{role} {A.value_label(role, value)}".strip())
        self.next_char(1)

    def later_char(self):
        i, c = self.current()
        if c is None or not self.save_char_btn.instate(['!disabled']):
            return
        self.session.later(c)
        self.mark(i, 'later')
        self.next_char(1)

    def use_name(self):
        i, c = self.current()
        sel = self.names.curselection()
        if c is None or not sel:
            return
        c = self.chars[i] = self.session.name(c, self.cands[sel[0]][1])
        self.mark(i, f"= {self.cands[sel[0]][0]}")
        if c.role:
            self.next_char(1)
        else:
            self.show_char()

    def no_name(self):
        self.next_char(1)

    # ---------- closing ----------

    def close(self):
        self.cancel()
        self.settings.update(geometry=self.geometry(), source=self.source.get(), no_breaks=self.nobreaks.get())
        A.save_settings(self.settings)
        if self.proof is not None:
            self.proof.close()
        self.destroy()
        try:
            self.tmp.cleanup()
        except OSError:
            pass
