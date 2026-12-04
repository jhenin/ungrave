#!/bin/sh
# Makes the Linux AppImage from PyInstaller's dist/ungrave/:  packaging/appimage.sh DIST_DIR OUT.AppImage [APPIMAGETOOL]
# (APPIMAGETOOL: the appimagetool program, default `appimagetool` on the PATH)
set -e
dist=$1; out=$2; tool=${3:-appimagetool}
here=$(cd "$(dirname "$0")" && pwd)
app=$(mktemp -d)/ungrave.AppDir
mkdir -p "$app/usr/share/applications" "$app/usr/share/icons/hicolor/512x512/apps"
cp -a "$dist/." "$app/usr/bin/"
cp "$here/ungrave.desktop" "$app/ungrave.desktop"
cp "$here/ungrave.desktop" "$app/usr/share/applications/ungrave.desktop"
cp "$here/icon.png" "$app/ungrave.png"
cp "$here/icon.png" "$app/usr/share/icons/hicolor/512x512/apps/ungrave.png"
cat > "$app/AppRun" <<'RUN'
#!/bin/sh
# `ungrave.AppImage` opens the window; `ungrave.AppImage cli score.pdf ...` runs the command line
here=$(dirname "$(readlink -f "$0")")
if [ "$1" = cli ]; then shift; exec "$here/usr/bin/ungrave-cli" "$@"; fi
exec "$here/usr/bin/ungrave" "$@"
RUN
chmod +x "$app/AppRun"
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$tool" --no-appstream "$app" "$out"
