// Loads Pyodide and ungrave's dependencies, converts each score, posts the results to serve.py.
importScripts('assets/pyodide/pyodide.js');
const t0 = performance.now();
const times = {};
const mark = k => { times[k] = (performance.now() - t0) / 1000; postMessage(`${k}: ${times[k].toFixed(2)} s`); };
const post = (name, body) => fetch('/out/' + encodeURIComponent(name), {method: 'POST', body});
const W = 'assets/wheels/';

async function main() {
  const results = {times, scores: {}, errors: []};
  try {
    const py = await loadPyodide({indexURL: 'assets/pyodide/'});
    mark('pyodide ready');
    await py.loadPackage(['micropip', 'numpy', 'requests']);
    mark('pyodide packages');
    await py.loadPackage(new URL(W + 'pymupdf-1.28.2-cp313-abi3-pyemscripten_2025_0_wasm32.whl', location).href);
    mark('pymupdf loaded');
    const wheels = (await (await fetch(W)).text()).match(/href="([^"]+\.whl)"/g)
      .map(h => h.slice(6, -1)).filter(n => !n.startsWith('pymupdf'))
      .map(n => new URL(W + n, location).href);
    py.globals.set('wheels', py.toPy(wheels));
    await py.runPythonAsync(`
import micropip
await micropip.install(list(wheels), deps=False)
`);
    mark('wheels installed');
    py.runPython(`
import os, time
os.environ['UNGRAVE_DATA'] = ''
t = time.perf_counter()
import pymupdf
t_pymupdf = time.perf_counter() - t
import ungrave, music21
t_import = time.perf_counter() - t
`);
    mark('ungrave imported');
    results.import_pymupdf = py.globals.get('t_pymupdf');
    results.import_all = py.globals.get('t_import');
    for (const name of await (await fetch('/scores.json')).json()) {
      const pdf = new Uint8Array(await (await fetch('/pdf/' + encodeURIComponent(name + '.pdf'))).arrayBuffer());
      py.FS.writeFile('/tmp/in.pdf', pdf);
      py.globals.set('name', name);
      try {
        const r = py.runPython(`
import json, time, traceback
t = time.perf_counter()
try:
    w = ungrave.convert('/tmp/in.pdf', '/tmp/out.musicxml', overwrite=True)
    res = {'time': time.perf_counter() - t, 'warnings': w}
except Exception:
    res = {'error': traceback.format_exc()}
json.dumps(res)
`);
        const res = JSON.parse(r);
        results.scores[name] = res;
        if (!res.error) await post(name + '.musicxml', py.FS.readFile('/tmp/out.musicxml'));
        postMessage(`${name}: ${res.error ? 'ERROR ' + res.error : res.time.toFixed(2) + ' s, ' + res.warnings.length + ' warnings'}`);
      } catch (e) {
        results.scores[name] = {error: String(e)};
        postMessage(`${name}: JS error ${e}`);
      }
    }
  } catch (e) {
    results.errors.push(String(e && e.stack || e));
    postMessage('ERROR ' + e);
  }
  mark('done');
  await post('results.json', JSON.stringify(results, null, 1));
  await fetch('/done', {method: 'POST', body: ''});
}
main();
