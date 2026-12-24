#!/usr/bin/env bash
# Prepara el entorno y añade "Traductor (desarrollo)" al menú de aplicaciones. Se puede repetir.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

for orden in pw-record pw-cat pw-loopback pw-dump wpctl setpriv; do
    command -v "$orden" >/dev/null || { echo "Falta la orden $orden (PipeWire/util-linux)." >&2; exit 1; }
done
[ -x .venv/bin/pip ] || python3 -m venv .venv || {
    echo "Ejecuta antes: sudo apt install python3-venv" >&2; exit 1; }
.venv/bin/pip install --quiet --requirement requirements.txt

# Qt necesita libxcb-cursor; si el sistema no la tiene, se guarda una copia local.
if ! ldconfig -p | grep -q libxcb-cursor.so.0 && [ ! -e .venv/lib-extra/libxcb-cursor.so.0 ]; then
    temporal=$(mktemp -d)
    trap 'rm -rf "$temporal"' EXIT
    (cd "$temporal" && apt-get download libxcb-cursor0 >/dev/null && dpkg-deb -x ./*.deb x)
    mkdir -p .venv/lib-extra
    cp -L "$temporal"/x/usr/lib/*/libxcb-cursor.so.0 .venv/lib-extra/
fi

[ -e voces/es_ES-davefx-medium.onnx ] ||
    .venv/bin/python -m piper_tts.download_voices --download-dir voces es_ES-davefx-medium

menu="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$menu"
# Nombre distinto al del paquete .deb: si coincidieran, el lanzador local taparía al del paquete.
if grep -qF "Path=$PWD" "$menu/traductor.desktop" 2>/dev/null; then rm "$menu/traductor.desktop"; fi
cat > "$menu/traductor-desarrollo.desktop" <<FIN
[Desktop Entry]
Type=Application
Name=Traductor (desarrollo)
Comment=Subtítulos y voz en español de lo que suena en el PC
Exec="$PWD/.venv/bin/python" -m traductor
Path=$PWD
Icon=$PWD/recursos/traductor.svg
Categories=AudioVideo;Utility;
StartupWMClass=traductor
Terminal=false
FIN

echo "Listo. Abre \"Traductor (desarrollo)\" desde el menú de aplicaciones."
