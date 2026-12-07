# PyInstaller spec of the ungrave app (the window), one for every platform:
#   pyinstaller packaging/ungrave.spec      (from the repo root, in an environment with ungrave installed)
# Output: dist/ungrave/ (a folder: onefile would unpack ~300 MB at each launch); on macOS also dist/ungrave.app.
# The installers (Inno Setup, dmg, AppImage) are made from it by .github/workflows/build.yml.
import pathlib
import re
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = pathlib.Path(SPECPATH)
ROOT = HERE.parent
from ungrave import __version__  # the git tag's, through setuptools-scm (the installed package)
RELEASE = re.match(r'\d+(\.\d+)*', __version__).group(0)  # X.Y.Z: macOS wants no ".devN+gHASH"

datas = (collect_data_files('ungrave', includes=['fonts/data/*', 'gui/icon.svg'])
         + collect_data_files('verovio')
         # music21 without its corpus of scores (66 MB, never read by ungrave)
         + collect_data_files('music21', excludes=['corpus/**']))
hiddenimports = collect_submodules('ungrave') + collect_submodules('music21', filter=lambda m: '.corpus.' not in m
                                                                   and not m.endswith('.tests'))

# two programs sharing one folder: the window (`ungrave`) and the console program (`ungrave-cli`: the command line,
# and the window's conversion process, see gui.app.worker_command)
a = Analysis(
    [str(HERE / 'launch.py'), str(HERE / 'launch_cli.py')],
    pathex=[str(ROOT / 'src')],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=['tkinter', 'matplotlib', 'IPython', 'pytest', 'scipy', 'pandas', 'PyQt5', 'PyQt6', 'PySide2'],
    noarchive=False,
)
# PyMuPDF's optional layout analysis and its C headers are never used (~50 MB)
unused = ('pymupdf/layout', 'pymupdf/mupdf-devel')
a.datas = [d for d in a.datas if not d[0].replace('\\', '/').startswith(unused)]
a.binaries = [b for b in a.binaries if not b[0].replace('\\', '/').startswith(unused)]
pyz = PYZ(a.pure)
# (Windows takes the .ico; elsewhere PyInstaller converts the .png with Pillow, .icns for macOS)
icon = str(HERE / ('icon.ico' if sys.platform == 'win32' else 'icon.png'))
window, console = a.scripts[:-1], a.scripts[:-2] + a.scripts[-1:]  # (runtime hooks first, then one script each)
exe = EXE(pyz, window, [], exclude_binaries=True, name='ungrave', console=False, icon=icon)
cli = EXE(pyz, console, [], exclude_binaries=True, name='ungrave-cli', console=True, icon=icon)
coll = COLLECT(exe, cli, a.binaries, a.datas, name='ungrave')
if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='ungrave.app',
        icon=icon,
        bundle_identifier='io.github.jhenin.ungrave',
        version=RELEASE,
        info_plist={
            'CFBundleShortVersionString': RELEASE,
            'NSHighResolutionCapable': True,
            'CFBundleDocumentTypes': [{
                'CFBundleTypeName': 'PDF document',
                'CFBundleTypeRole': 'Viewer',
                'LSHandlerRank': 'Alternate',  # (offered in "Open with", never the default PDF reader)
                'LSItemContentTypes': ['com.adobe.pdf'],
            }],
        },
    )
