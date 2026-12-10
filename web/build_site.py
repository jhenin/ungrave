"""Builds the GitHub Pages site: the download page (docs/) at the root and the web app (web/) at app/.

    python web/build_site.py --out SITE [--wheel dist/ungrave-X-py3-none-any.whl]

The app's large assets are not copied: Pyodide and verovio come from jsDelivr, PyMuPDF's WebAssembly wheel
and the small pure-Python wheels from PyPI (all with CORS and long caching), at the versions pinned below.
Only ungrave's wheel (built from this checkout unless given) and music21's wheel without its corpus
(`trim_music21.py`) are served by the site itself. app/config.json names them all for worker.js and sw.js.
"""
import argparse
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from trim_music21 import trim  # noqa: E402

# Pyodide 0.29 is CPython 3.13, ABI pyemscripten_2025_0: PyMuPDF's wasm wheel must match it
PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/'
VEROVIO = 'https://cdn.jsdelivr.net/npm/verovio@6.4.1/dist/verovio-toolkit-wasm.js'
PYMUPDF = ('pymupdf', '1.28.2', 'pyemscripten_2025_0_wasm32')
MUSIC21 = ('music21', '10.5.2')
# what `import music21` needs besides Pyodide's own requests (checked: not numpy, joblib or jsonpickle)
PURE = [('fonttools', '4.69.1'), ('more-itertools', '11.2.1'), ('webcolors', '25.10.0'), ('chardet', '7.7.0')]
APP_FILES = ['index.html', 'worker.js', 'app.py', 'verovio_shim.py', 'sw.js', 'manifest.webmanifest',
             'licences.html']


def pypi_wheel(name, version, tag='py3-none-any'):
    """(url, sha256, filename) of the wheel of `name`==`version` on PyPI whose name ends with `tag`."""
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/{version}/json') as r:
        files = json.load(r)['urls']
    for f in files:
        if f['filename'].endswith(f'{tag}.whl'):
            return f['url'], f['digests']['sha256'], f['filename']
    raise SystemExit(f'no {tag} wheel of {name} {version} on PyPI')


def download(url, sha256, dst):
    with urllib.request.urlopen(url) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit(f'{url}: checksum mismatch')
    dst.write_bytes(data)
    return dst


def build_wheel(dst):
    """ungrave's wheel from this checkout (its version: the git tag, setuptools-scm)."""
    subprocess.run(['uv', 'build', '--wheel', '-o', str(dst), str(ROOT)], check=True)
    return next(dst.glob('ungrave-*.whl'))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--out', type=pathlib.Path, required=True, help='site folder (replaced)')
    ap.add_argument('--wheel', type=pathlib.Path, help="ungrave's wheel (default: built from this checkout)")
    args = ap.parse_args(argv)

    out = args.out
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / 'docs', out)
    app = out / 'app'
    wheels = app / 'wheels'
    wheels.mkdir(parents=True)
    for f in APP_FILES:
        shutil.copy2(HERE / f, app / f)

    if args.wheel:
        ours = pathlib.Path(shutil.copy2(args.wheel, wheels))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            ours = pathlib.Path(shutil.copy2(build_wheel(pathlib.Path(tmp)), wheels))
    with tempfile.TemporaryDirectory() as tmp:
        url, sha, name = pypi_wheel(*MUSIC21)
        music21 = trim(download(url, sha, pathlib.Path(tmp) / name), wheels)

    config = {
        'pyodide': PYODIDE,
        'verovio': VEROVIO,
        'pymupdf': pypi_wheel(*PYMUPDF)[0],
        'wheels': [pypi_wheel(*p)[0] for p in PURE] + [f'wheels/{music21.name}', f'wheels/{ours.name}'],
    }
    (app / 'config.json').write_text(json.dumps(config, indent=1) + '\n')
    (out / '.nojekyll').write_text('')
    print(f'{out}: app with {ours.name}, {music21.name} ({music21.stat().st_size // 1000} kB, trimmed)')


if __name__ == '__main__':
    main()
