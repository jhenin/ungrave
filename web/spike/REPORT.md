# ungrave in the browser (Pyodide): feasibility test, 2026-12-10

Verdict: **viable with no change to ungrave and no Rust.** The unchanged reader, PyMuPDF and music21 run in
Pyodide in headless Firefox and give byte-identical MusicXML to the native run on five test scores.
The costs are a 57 MB first download (about 42 MB without music21's corpus) and conversions about 2.3 times
slower than native.

## Setup

| Component | Version | Source |
|---|---|---|
| Pyodide | 0.29.5 (CPython 3.13.2, ABI `pyemscripten_2025_0`) | GitHub release (core) + its numpy, requests, micropip |
| PyMuPDF | 1.28.2, official wasm32 wheel | PyPI (`pymupdf-1.28.2-cp313-abi3-pyemscripten_2025_0_wasm32.whl`), loaded with `pyodide.loadPackage(url)` |
| music21, fonttools, more-itertools, webcolors, jsonpickle, chardet, joblib | desktop versions (10.5.2, 4.69.1, ...) | PyPI pure-Python wheels, `micropip.install(..., deps=False)` |
| ungrave | 0.5.1.dev3 (commit 3350a95), unchanged | `uv build --wheel`, `deps=False` |

Files: `serve.py` (serves the page, counts bytes, saves what the page posts), `index.html` + `worker.js`
(Pyodide in a Web Worker; `UNGRAVE_DATA=''`; `ungrave.convert` on Pyodide's in-memory files), `run.sh`
(headless Firefox, fresh profile = cold cache), `same.py` (compares outputs ignoring the encoding date and the
random part ids). Assets in `assets/` (downloaded, not versioned).

## Output

Identical to the native run (same library versions) on all five scores, in both runs:
Schütz (MuseScore), Blacking Te Deum (Sibelius, 25 pages), Brahms Zum Schluss (Capella), Werrecore (LilyPond,
glyph names), Dowland (read by glyph shapes: fontTools outlines and numpy). Same warnings too.
PyMuPDF 1.28.2 and 2.2 give identical outputs natively, so the browser's older PyMuPDF costs nothing.

## Download (cold cache, from serve.py's byte counts)

| Part | MB |
|---|---|
| music21 wheel (13.3 MB of it is the corpus, 1.7 MB tests) | 20.1 |
| PyMuPDF wheel (`libmupdf.so` 15.5) | 18.4 |
| Pyodide runtime (`pyodide.asm.wasm` 8.7, stdlib 2.4, js 1.1) | 12.2 |
| numpy | 2.8 |
| fonttools | 1.3 |
| others (chardet 0.7, joblib 0.3, requests & deps, micropip) | 1.4 |
| ungrave | 0.3 |
| **Total** | **57.0** |

A music21 wheel without its corpus would bring it to about 42 MB. In the warm run Firefox served the
micropip-installed wheels from its cache but fetched Pyodide's own files again (34 MB, from localhost): how a real
host's caching behaves was not measured.

## Time (headless Firefox on this machine, localhost: no network time)

Start-up to ready: 6.2 s cold (6.7 s warm): Pyodide 1.0, its packages 0.4, PyMuPDF 0.7, wheels installed 1.3,
`import ungrave, music21` 2.8 (of which `import pymupdf` 0.9).

| Score | Native (s) | Browser (s) | Ratio |
|---|---|---|---|
| Schütz (6 pages) | 0.73 | 1.54 | 2.1 |
| Blacking Te Deum (25 pages) | 1.59 | 3.74 | 2.4 |
| Brahms Zum Schluss | 0.64 | 1.44 | 2.3 |
| Werrecore | 0.62 | 1.56 | 2.5 |
| Dowland (by shapes) | 0.46 | 1.03 | 2.2 |

## Not tested

Glyph teaching and user data in browser storage, Chrome and Safari, a real host (download time, caching),
memory use. (The proof works: see below.)

## Interactive page (`app.html`)

`python3 serve.py 8000`, then open http://127.0.0.1:8000/app.html. Open or drop a PDF: it converts with
ungrave's own `convert(..., proof=...)` and shows the proof pages, the warnings (click one with a page to
jump there) and the downloads (.mxl, .musicxml, proof PDF). Options: pages, source, keep breaks.

The proof is `proof.py` unchanged: `verovio_shim.py` is a `verovio` module that passes its calls to verovio's
JavaScript toolkit (6.4.1, `assets/verovio/`, 7.4 MB more to download). On Brahms Zum Schluss the browser's proof
is pixel-identical to the native one, and the MusicXML identical. `app.html?test=NAME` opens `tests/NAME.pdf`
and posts the result back to serve.py (automated check).

## Production build (`web/`, `build_site.py`), measured 2026-12-10

Pyodide and verovio from jsDelivr (brotli), PyMuPDF and the small wheels from PyPI, music21 without its corpus
(4.1 MB instead of 20.1) and ungrave from the site; numpy, verovio and `import music21` load in the background after
"ready". On the wire, first visit: **35.7 MB** (PyMuPDF 18.4, Pyodide 5.4, numpy 2.8, music21 4.1, verovio 2.0,
fonttools 1.3, the rest 1.7). Later visits: everything versioned from the service worker's cache (checked: a second
run fetched only the app's own small files).

Five public test scores in headless Firefox, breaks left out (the default): MusicXML identical to native
(`native_ref.py`, `same.py`). Proof: Brahms pixel-identical; Te Deum 24 of 25 pages identical, page 8 differs by one
slur's curve by a pixel (verovio's JS and Python builds). Te Deum with its proof: 11.7 s in the browser, 4.9 s native.
