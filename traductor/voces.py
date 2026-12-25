"""Descarga de las voces de Piper, con versión fija y huella comprobada."""

import hashlib
import sys
import tempfile
import urllib.request
from pathlib import Path

REVISION = "97f2183611472245675bc257b5849a85ad0e853e"
URL = "https://huggingface.co/rhasspy/piper-voices/resolve/" + REVISION

# Modelo -> SHA-256 de (.onnx, .onnx.json) en esa revisión.
HUELLAS = {
    "es_ES-davefx-medium": (
        "d2c9224e122321aac3c33343957fff4d0f465226cb74c66b0f520ca3f8c0dd07",
        "7d82d069eccca0f87963bd23c33166fe1ef6d24a6b231543931bfe692397f256"),
    "es_ES-sharvard-medium": (
        "234dc4cf0fdb53ccb76b9b2c4d7ef1330364762674c1b78c1b62d8608c528a54",
        "c3d92a576c2fb5ac5120c9feeb6dd09e6577a564e20c75b91981ee1ceb441a90"),
    "es_MX-ald-medium": (
        "6ca4b9bc22b3fa19792c212822186fa0f34cb73c1bdced6be83e4038aa946e10",
        "94bd0137c7736b2b13ec5c04943e4a0a121b2793ad4bf20c64d625365839edc9"),
    "es_MX-claude-high": (
        "3ef40a71ea63852cd8ab7e6fa7d2ecdcfa67a0b47c9c48e3f10e02ee02083ea0",
        "1afc81f703c0e4cb3b4d7c0dca096b8b54a98806807f0170cf5eb5557723c12d"),
    "es_AR-daniela-high": (
        "7ceb1fc0dab349418c5b54a639ae9ee595212d7c9ea422220d8419163d5cc985",
        "aedbf69647e1d754c62ecf8e0366ca5f16af3e768e3c6b5329af6eb6bde3852b"),
    "en_US-john-medium": (
        "789c6c875726e627ddee93d51d8727859abe9c091c3d141591f4b83c2072e988",
        "af60f177b6b550f3d7a302720c0fb89e7f94a82b5dca464775ef63b1c69ba09a"),
    "en_US-ljspeech-medium": (
        "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22",
        "141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860"),
}


def _huella(ruta: Path) -> str:
    with ruta.open("rb") as archivo:
        return hashlib.file_digest(archivo, "sha256").hexdigest()


def _descargar(url: str, destino: Path, huella: str) -> None:
    # Se comprueba antes de darle su nombre: nunca queda en uso un archivo distinto.
    with tempfile.TemporaryDirectory(prefix=".descarga-", dir=destino.parent) as carpeta:
        temporal = Path(carpeta) / destino.name
        suma = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=30) as respuesta, temporal.open("wb") as salida:
                while bloque := respuesta.read(1 << 20):
                    suma.update(bloque)
                    salida.write(bloque)
        except OSError as error:
            raise RuntimeError(f"no se pudo descargar la voz ({error})") from None
        if suma.hexdigest() != huella:
            raise RuntimeError("la voz descargada no es la esperada y se ha descartado")
        temporal.replace(destino)


def preparar(modelo: str, carpeta: Path) -> Path:
    """Devuelve la ruta del modelo ya comprobado; lo descarga si falta o no coincide."""
    carpeta.mkdir(parents=True, exist_ok=True)
    idioma, nombre, calidad = modelo.split("-")
    base = f"{URL}/{idioma[:2]}/{idioma}/{nombre}/{calidad}/"
    for extension, huella in zip((".onnx", ".onnx.json"), HUELLAS[modelo]):
        ruta = carpeta / (modelo + extension)
        if not ruta.exists() or _huella(ruta) != huella:
            _descargar(base + ruta.name, ruta, huella)
    return carpeta / f"{modelo}.onnx"


if __name__ == "__main__":  # Lo usa instalar.sh: python -m traductor.voces MODELO CARPETA
    preparar(sys.argv[1], Path(sys.argv[2]))
