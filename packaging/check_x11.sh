#!/bin/sh
# Checks that PyInstaller bundled every XCB and xkbcommon library Qt's X11 platform needs:
#   packaging/check_x11.sh DIST_DIR
# (one left out is taken from the user's system, and may not match the bundled ones. libxcb.so.1 itself is always the
# system's: PyInstaller leaves it out on purpose)
set -e
lib=$1/_internal
needed=$(readelf -d "$lib/PySide6/Qt/lib/libQt6XcbQpa.so.6")
needed=$(echo "$needed" | grep -oE 'lib(xcb-|xkbcommon)[A-Za-z0-9-]*\.so\.[0-9]+' | sort -u)
missing=
for l in $needed; do [ -e "$lib/$l" ] || missing="$missing $l"; done
if [ -z "$needed" ] || [ -n "$missing" ]; then echo "X11 libraries not bundled:${missing:- none found}" >&2; exit 1; fi
