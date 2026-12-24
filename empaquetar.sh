#!/usr/bin/env bash
# Crea dist/traductor_VERSION_amd64.deb. No necesita sudo.
# El responsable sale de MANTENEDOR o de la configuración de Git.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
PYTHON_SHA=ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' traductor/__init__.py)
mantenedor=${MANTENEDOR:-"$(git config user.name) <$(git config user.email)>"}

mkdir -p dist/cache
[ -e dist/cache/python.tar.gz ] || curl -fsSL -o dist/cache/python.tar.gz "$PYTHON_URL"
echo "$PYTHON_SHA  dist/cache/python.tar.gz" | sha256sum --check --quiet

raiz=$(mktemp -d -p "$PWD/dist")  # En disco: /tmp puede estar en memoria.
trap 'rm -rf "$raiz"' EXIT
chmod 755 "$raiz"
lib="$raiz/usr/lib/traductor"
doc="$raiz/usr/share/doc/traductor"
mkdir -p "$raiz"/{DEBIAN,usr/bin,usr/share/applications,usr/share/icons/hicolor/scalable/apps} "$lib" "$doc"

tar -xzf dist/cache/python.tar.gz -C "$lib"
"$lib/python/bin/python3" -I -m pip install --quiet --no-compile --require-hashes --only-binary :all: \
    --disable-pip-version-check --cache-dir "$PWD/dist/cache/pip" -r requirements.txt

# Se quita lo que la aplicación no usa.
sitio=$(echo "$lib"/python/lib/python3.*/site-packages)
rm -rf "$sitio"/pip "$sitio"/pip-* "$lib"/python/{include,share} "$lib"/python/lib/{tcl*,tk*,itcl*,thread*,pkgconfig} \
    "$lib"/python/lib/python3.*/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3}
(cd "$sitio/PySide6" && rm -rf Qt/qml Qt/translations Qt/libexec examples ./*.pyi \
    assistant designer linguist lrelease lupdate qmlformat qmllint qmlls balsam* svgtoqml \
    Qt/lib/libQt6{Quick,Qml,Designer,Labs,WaylandCompositor,Help,Sql,Test,UiTools,Concurrent,PrintSupport}* \
    QtQuick* QtQml* QtDesigner* QtLabs* QtHelp* QtSql* QtTest* QtUiTools* QtConcurrent* QtPrintSupport* QtOpenGL* \
    libpyside6qml* Qt/plugins/{qmltooling,qmllint,designer,sqldrivers,printsupport,wayland-graphics-integration-server})
find "$lib/python/bin" -type f ! -name 'python3.*' -delete
find "$lib/python/bin" -xtype l -delete
cp -r traductor recursos "$lib/"
find "$lib" -name __pycache__ -type d -prune -exec rm -rf {} +

cat > "$raiz/usr/bin/traductor" <<'FIN'
#!/bin/sh
# Aislado del Python del sistema y del usuario.
base=$(dirname "$(readlink -f "$0")")/../lib/traductor
export PYTHONPATH="$base" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset PYTHONHOME
exec "$base/python/bin/python3" -P -m traductor "$@"
FIN
chmod 755 "$raiz/usr/bin/traductor"
cp recursos/traductor.svg "$raiz/usr/share/icons/hicolor/scalable/apps/"
cat > "$raiz/usr/share/applications/traductor.desktop" <<'FIN'
[Desktop Entry]
Type=Application
Name=Traductor
Comment=Subtítulos y voz en español de lo que suena en el PC
Exec=traductor
Icon=traductor
Categories=AudioVideo;
StartupWMClass=traductor
Terminal=false
FIN
cp README.md "$doc/"
cat > "$doc/copyright" <<FIN
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: Traductor

Files: *
Copyright: 2026 ${mantenedor%% <*}
License: GPL-3+
 El texto completo está en /usr/share/common-licenses/GPL-3.
 El código fuente de la aplicación está en /usr/lib/traductor/traductor.

Files: usr/lib/traductor/python/*
Copyright: sus respectivos autores
License: varias
 Python (PSF-2.0), piper-tts con espeak-ng (GPL-3.0), PySide6 (LGPL-3.0),
 onnxruntime (MIT), numpy y websockets (BSD-3-Clause), entre otras.
 Las licencias están en las carpetas *.dist-info de site-packages.
 Código fuente: https://github.com/OHF-Voice/piper1-gpl
 https://code.qt.io/cgit/pyside/pyside-setup.git
 https://github.com/astral-sh/python-build-standalone
FIN
cat > "$raiz/DEBIAN/control" <<FIN
Package: traductor
Version: $version
Architecture: amd64
Maintainer: $mantenedor
Installed-Size: $(du -sk "$raiz/usr" | cut -f1)
Depends: libc6 (>= 2.34), pipewire-bin (>= 1.4), wireplumber (>= 0.5), util-linux, ca-certificates, xwayland | xserver-xorg, libxcb-cursor0, libxkbcommon-x11-0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-shm0, libxcb-sync1, libxcb-xfixes0, libxcb-xkb1, libx11-xcb1, libegl1, libgl1, libfontconfig1, libfreetype6, libdbus-1-3, libglib2.0-0t64 | libglib2.0-0, libstdc++6
Section: sound
Priority: optional
Description: Subtítulos y voz en español de lo que suena en el PC
 Captura el sonido que reproduce el ordenador, lo traduce con Soniox y lo
 muestra como subtítulos, con voz opcional. Programa experimental.
 .
 Necesita una cuenta propia de Soniox, un servicio externo de pago con el que
 este proyecto no tiene ninguna relación.
FIN
chmod -R u=rwX,go=rX "$raiz"
dpkg-deb --root-owner-group --threads-max=4 -Zxz --build "$raiz" "dist/traductor_${version}_amd64.deb"
