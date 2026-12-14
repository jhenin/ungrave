# The web app

ungrave unchanged in the browser: Pyodide (CPython in a Web Worker), PyMuPDF's WebAssembly wheel; nothing in `src/` knows about it.

- `index.html` (page), `worker.js` (loading, conversion), `app.py` (Python side), `verovio_shim.py` (a `verovio` module over its
  JavaScript toolkit, so that `proof.py` runs as is), `sw.js` (service worker: cache, our own files network-first).
- `build_site.py` makes the Pages site: `docs/` at the root, the app at `app/`, the pinned addresses of Pyodide, verovio and the wheels
  (jsDelivr, PyPI) in `app/config.json`; only ungrave's wheel is served by the site. PyMuPDF's wheel must match Pyodide's ABI
  (0.29: CPython 3.13, `pyemscripten_2025_0`): change them together.
- No user glyph data in the browser (`UNGRAVE_DATA=''`), no processes to start. numpy loads apart (glyph shapes only).
- Check: `test_app.sh` converts scores in headless Firefox; `native_ref.py` and `spike/same.py` compare with the native output (the
  workflow's `web` job). A slow CDN makes it time out at Pyodide's download, not ungrave's fault: look at what was served.
- `spike/REPORT.md`: the feasibility test (sizes, times; before music21 was dropped).
