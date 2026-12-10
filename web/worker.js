// The web app's worker: Pyodide with ungrave, and verovio's JS toolkit behind a `verovio` Python module
// (verovio_shim.py), so that ungrave's own proof.py makes the proof. Assets and versions: config.json.
'use strict';
const t0 = performance.now();
const say = (kind, data) => postMessage({kind, ...data});
const step = text => say('status', {text});
let py, background;

async function init() {
  const config = await (await fetch('config.json')).json();
  const abs = u => new URL(u, location).href;
  // every download starts now; Pyodide and micropip then find them in the browser's cache
  const wheels = config.wheels.map(abs);
  for (const u of [abs(config.pymupdf), ...wheels]) fetch(u).catch(() => {});
  const verovioText = fetch(config.verovio).then(r => r.text());
  const shim = fetch('verovio_shim.py').then(r => r.text());
  const app = fetch('app.py').then(r => r.text());

  step('Loading Python…');
  importScripts(config.pyodide + 'pyodide.js');
  py = await loadPyodide({indexURL: config.pyodide});
  step('Loading PyMuPDF…');
  await py.loadPackage(['micropip', 'requests']);
  await py.loadPackage(abs(config.pymupdf));
  step('Loading ungrave…');
  py.globals.set('wheels', py.toPy(wheels));
  await py.runPythonAsync('import micropip\nawait micropip.install(list(wheels), deps=False)');
  py.FS.mkdirTree('/home/pyodide/web');
  py.FS.writeFile('/home/pyodide/web/verovio.py', await shim);
  py.FS.writeFile('/home/pyodide/web/app.py', await app);
  py.runPython('import sys; sys.path.insert(0, "/home/pyodide/web"); import app');
  say('ready', {backends: py.runPython('app.backends()').toJs(), version: py.runPython('app.version()'),
                seconds: (performance.now() - t0) / 1000});

  // what a conversion needs, while the page waits for a file
  background = (async () => {
    importScripts(URL.createObjectURL(new Blob([await verovioText], {type: 'text/javascript'})));
    if (!verovio.module.calledRun) await new Promise(ok => { verovio.module.onRuntimeInitialized = ok; });
    await py.loadPackage('numpy');  // glyph shapes only (a renumbered music font)
    py.runPython('app.preload()');
  })();
}

async function convert(m) {
  const t = performance.now();
  step('Converting…');
  await background;
  const pdf = '/tmp/' + (m.name.replace(/[^\w.-]/g, '_') || 'score.pdf');
  py.FS.writeFile(pdf, new Uint8Array(m.bytes));
  py.globals.set('args', py.toPy([pdf, m.first, m.last, m.source, m.breaks]));
  const res = JSON.parse(py.runPython('import json; json.dumps(app.convert(*args))'));
  py.FS.unlink(pdf);
  if (res.error) return say('error', res);
  say('result', {
    warnings: res.warnings, hint: res.hint, pages: res.pages, sizes: res.sizes,
    seconds: (performance.now() - t) / 1000,
    mxl: py.FS.readFile(res.mxl), musicxml: py.FS.readFile(res.musicxml), proof: py.FS.readFile(res.proof),
  });
}

function page(m) {
  py.globals.set('args', py.toPy([m.index, m.zoom]));
  const png = py.runPython('app.page_png(*args)').toJs();
  say('page', {index: m.index, png});
}

const ready = init().catch(e => say('fatal', {error: String(e && e.stack || e)}));
onmessage = async e => {
  await ready;
  try {
    if (e.data.kind === 'convert') await convert(e.data);
    else if (e.data.kind === 'page') page(e.data);
  } catch (err) {
    say('error', {error: String(err && err.stack || err)});
  }
};
