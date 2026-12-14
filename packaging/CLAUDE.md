# Packaging and releases

- `ungrave.spec` (PyInstaller): two programs in one folder, the window `ungrave` and the console `ungrave-cli`, which also runs the
  window's worker (`--worker JSON`: a Windows window program has no standard output). Then `ungrave.iss` (Windows, per-user installer),
  a disk image (macOS), `appimage.sh` (Linux). The apps are unsigned (the owner's decision).
- Linux: every X11 library of Qt's xcb plugin must be bundled (`check_x11.sh`): ours with the system's libxkbcommon-x11 crashes.
- `.github/workflows/build.yml`: by hand, builds and tests everything without releasing; on a `v*` tag it also publishes the GitHub
  release, PyPI (trusted publishing) and the Pages site. The version is the git tag (setuptools-scm).
- `MANIFEST.in` keeps the test scores and these notes out of the source distribution.
- Locally: a clone, a fresh environment with `pyinstaller pillow`, `pyinstaller packaging/ungrave.spec`, then the workflow's test steps.
