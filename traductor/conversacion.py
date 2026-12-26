"""Guarda la conversación en Markdown, lista para leerla o para que otra IA la resuma."""

import os
import subprocess
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .soniox import Bloque

NOMBRES = {"es": "ES", "en": "EN"}


def carpeta_conversaciones() -> Path:
    try:
        documentos = Path(subprocess.run(
            ["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=2,
        ).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        documentos = Path()
    # Sin carpeta de documentos configurada, xdg-user-dir devuelve la personal.
    if not documentos.is_absolute() or documentos == Path.home():
        documentos = Path.home() / "Documentos"
    return documentos / "Traductor"


def preparar_carpeta(carpeta: Path) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    return carpeta


class Conversacion:
    """Un archivo por conversación. Se crea con la primera frase y se escribe bloque a bloque.

    Se puede usar desde varios hilos. Un fallo de disco nunca detiene la traducción:
    se avisa una vez con `al_fallar` y se deja de guardar.
    """

    def __init__(self, llamada: bool = False, carpeta: Path | None = None,
                 al_fallar: Callable[[str], None] = lambda mensaje: None):
        self.llamada, self.carpeta, self.al_fallar = llamada, carpeta, al_fallar
        self.ruta: Path | None = None
        self._cerrada = False
        self._inicio: datetime | None = None
        self._cerrojo = threading.Lock()

    def anotar(self, quien: str, bloque: Bloque) -> None:
        lineas = [f"[{bloque.inicio:%H:%M:%S}] {quien}"]
        if bloque.traducido and bloque.original:
            origen = NOMBRES.get(bloque.idioma_original, bloque.idioma_original.upper())
            lineas.append(f"{origen or 'Original'}: {' '.join(bloque.original.split())}")
        texto = bloque.traduccion or bloque.original
        # Sin traducción todavía (por ejemplo, tras un corte) no se sabe el idioma.
        idioma = NOMBRES[bloque.idioma] if bloque.traduccion else "Sin traducir"
        lineas.append(f"{idioma}: {' '.join(texto.split())}")
        self._escribir("  \n".join(lineas) + "\n\n", bloque.inicio)

    def cerrar(self) -> None:
        if self.ruta:
            fin = datetime.now()
            minutos = max(1, round((fin - self._inicio).total_seconds() / 60))
            self._escribir(f"---\nFin: {fin:%Y-%m-%d %H:%M} (duración aproximada: {minutos} min)\n")
        self._cerrada = True

    def _escribir(self, texto: str, inicio: datetime | None = None) -> None:
        with self._cerrojo:
            if self._cerrada:
                return
            try:
                if self.ruta is None:
                    self._crear(inicio)
                # Se abre cada vez: lo anterior queda en disco aunque el programa muera.
                with os.fdopen(os.open(self.ruta, os.O_WRONLY | os.O_APPEND), "w",
                               encoding="utf-8") as archivo:
                    archivo.write(texto)
                return
            except OSError as error:
                self._cerrada = True
                fallo = f"Se dejó de guardar la conversación: {error.strerror or error}"
        self.al_fallar(fallo)

    def _crear(self, inicio: datetime) -> None:
        carpeta = preparar_carpeta(self.carpeta or carpeta_conversaciones())
        base, numero = f"{inicio:%Y-%m-%d_%H-%M-%S}", 1
        while True:
            ruta = carpeta / (f"{base}.md" if numero == 1 else f"{base}_{numero}.md")
            try:
                # Solo legible por este usuario, y sin pisar nunca otra conversación.
                descriptor = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                numero += 1
        participantes = (
            "«Yo» es el usuario de este ordenador (micrófono). «Otro» es todo lo que sonó en el "
            "ordenador: pueden ser varias personas." if self.llamada else
            "«Audio» es todo lo que sonó en el ordenador: pueden ser varias personas. "
            "No incluye el micrófono del usuario.")
        with os.fdopen(descriptor, "w", encoding="utf-8") as archivo:
            archivo.write(
                f"# Conversación {inicio:%Y-%m-%d %H:%M}\n\n"
                f"- Tipo: {'llamada traducida en los dos sentidos' if self.llamada else 'audio del ordenador'}\n"
                f"- Participantes: {participantes}\n"
                "- Aviso: transcripción y traducción automáticas, pueden tener errores. "
                "Ante la duda, vale el texto original.\n"
                "- Orden: si dos personas hablan a la vez, guíate por la hora de cada intervención."
                "\n\n---\n\n")
        self.ruta, self._inicio = ruta, inicio
