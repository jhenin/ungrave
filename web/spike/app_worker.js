// The page's worker: Pyodide with ungrave, verovio's JS toolkit behind a `verovio` Python module.
importScripts('assets/pyodide/pyodide.js', 'assets/verovio/verovio-toolkit-wasm.js');
const t0 = performance.now();
const say = (kind, data) => postMessage({kind, ...data});
const step = text => say('status', {text: `${text} (${((performance.now() - t0) / 1000).toFixed(1)} s)`});
let py;

async function init() {
  const veroReady = new Promise(ok => { verovio.module.onRuntimeInitialized = ok; });
  step('Loading Python');
  py = await loadPyodide({indexURL: 'assets/pyodide/'});
  step('Loading packages');
  await py.loadPackage(['micropip', 'numpy', 'requests']);
  await py.loadPackage(new URL('assets/wheels/pymupdf-1.28.2-cp313-abi3-pyemscripten_2025_0_wasm32.whl', location).href);
  const listing = await (await fetch('assets/wheels/')).text();
  const wheels = listing.match(/href="([^"]+\.whl)"/g).map(h => h.slice(6, -1))
    .filter(n => !n.startsWith('pymupdf')).map(n => new URL('assets/wheels/' + n, location).href);
  py.globals.set('wheels', py.toPy(wheels));
  await py.runPythonAsync('import micropip\nawait micropip.install(list(wheels), deps=False)');
  step('Loading verovio');
  await veroReady;
  for (const f of ['verovio_shim.py', 'app.py']) {
    py.FS.writeFile('/home/pyodide/' + (f === 'verovio_shim.py' ? 'verovio.py' : f), await (await fetch(f)).text());
  }
  step('Importing ungrave');
  py.runPython('import sys; sys.path.insert(0, "/home/pyodide"); import app');
  say('ready', {backends: py.runPython('app.backends()').toJs(),
                seconds: (performance.now() - t0) / 1000});
}

async function convert(m) {
  const t = performance.now();
  const pdf = '/tmp/' + m.name.replace(/[^\w.-]/g, '_');
  py.FS.writeFile(pdf, new Uint8Array(m.bytes));
  py.globals.set('args', py.toPy([pdf, m.first, m.last, m.source, m.breaks, m.zoom]));
  const r = py.runPython('import json; json.dumps(app.convert(*args))');
  const res = JSON.parse(r);
  py.FS.unlink(pdf);
  if (res.error) return say('error', res);
  say('result', {
    warnings: res.warnings,
    seconds: (performance.now() - t) / 1000,
    mxl: py.FS.readFile(res.mxl),
    musicxml: py.FS.readFile(res.musicxml),
    proof: py.FS.readFile(res.proof),
    pages: res.pages.map(p => py.FS.readFile(p)),
  });
}

const ready = init().catch(e => say('error', {error: String(e && e.stack || e)}));
onmessage = async e => {
  await ready;
  try { await convert(e.data); } catch (err) { say('error', {error: String(err && err.stack || err)}); }
};
