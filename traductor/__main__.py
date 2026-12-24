"""Fase 1: subtítulos en español de lo que suena en el PC, en la terminal."""

import argparse
import asyncio
import shutil
import statistics
import sys
from collections import deque
from pathlib import Path

from .captura import MS_BLOQUE, capturar, hay_sonido
from .soniox import ErrorSoniox, Sesion, Subtitulo

PRECIO_HORA = 0.18  # Dólares, estimación publicada por Soniox.
BLOQUES_PREVIOS = 5  # Medio segundo, para no perder la primera palabra.
ERRORES_PERMANENTES = {400, 401, 402, 403}


def leer_clave() -> str:
    archivo = Path(__file__).resolve().parent.parent / ".env"
    if archivo.exists():
        for linea in archivo.read_text().splitlines():
            nombre, _, valor = linea.partition("=")
            if nombre.strip() == "SONIOX_API_KEY" and valor.strip():
                return valor.strip().strip("\"'")
    sys.exit(f"Falta SONIOX_API_KEY en {archivo}")


class Terminal:
    def __init__(self, con_original: bool):
        self.con_original = con_original
        self.interactiva = sys.stdout.isatty()

    def mostrar(self, sub: Subtitulo) -> None:
        if sub.terminado:
            self.limpiar()
            if self.con_original and sub.original.strip() != sub.firme.strip():
                print(f"\033[2m{sub.original.strip()}\033[0m" if self.interactiva
                      else f"[en] {sub.original.strip()}")
            if sub.firme.strip():
                print(sub.firme.strip(), flush=True)
        elif self.interactiva:
            texto = (sub.firme + sub.provisional).strip()
            ancho = shutil.get_terminal_size().columns - 1
            self.limpiar()
            print(texto[-ancho:], end="", flush=True)

    def limpiar(self) -> None:
        if self.interactiva:
            print("\r\033[K", end="")


def aviso(texto: str) -> None:
    print(f"· {texto}", file=sys.stderr, flush=True)


async def traducir(opciones, clave: str, sesiones: list[Sesion]) -> None:
    pantalla = Terminal(opciones.original)
    previos: deque[bytes] = deque(maxlen=BLOQUES_PREVIOS)
    cola: asyncio.Queue | None = None
    tarea: asyncio.Task | None = None
    callados = fallos = 0
    limite = opciones.pausa * 1000 // MS_BLOQUE

    aviso("Esperando sonido. Ctrl+C para salir.")
    captura = capturar(opciones.salida)
    try:
        async for bloque in captura:
            sonido = hay_sonido(bloque)
            callados = 0 if sonido else callados + 1

            if tarea and tarea.done():
                error = tarea.exception()
                tarea = cola = None
                if error:
                    while isinstance(error, BaseExceptionGroup):
                        error = error.exceptions[0]
                    codigo = getattr(error, "codigo", None) or getattr(
                        getattr(error, "response", None), "status_code", None)
                    fallos += 1
                    if codigo in ERRORES_PERMANENTES or fallos >= 5:
                        raise error
                    aviso(f"Conexión perdida ({error}). Reintentando.")
                    await asyncio.sleep(fallos)
                else:
                    fallos = 0

            if cola is None:
                previos.append(bloque)
                if sonido and tarea is None:
                    cola = asyncio.Queue()
                    for previo in previos:
                        cola.put_nowait(previo)
                    previos.clear()
                    sesion = Sesion(clave, pantalla.mostrar)
                    sesiones.append(sesion)
                    tarea = asyncio.create_task(sesion.ejecutar(cola))
                    aviso("Sonido detectado: traduciendo.")
            else:
                cola.put_nowait(bloque)
                if callados >= limite:
                    cola.put_nowait(None)
                    cola = None
                    aviso("Silencio: conexión en pausa, sin coste.")
    finally:
        await captura.aclose()
        if tarea and not tarea.done():
            if cola:
                cola.put_nowait(None)
            try:
                await asyncio.wait_for(tarea, timeout=5)
            except (TimeoutError, Exception):
                pass


def resumen(sesiones: list[Sesion]) -> None:
    segundos = sum(s.segundos for s in sesiones)
    retrasos = [r for s in sesiones for r in s.retrasos]
    coste = segundos / 3600 * PRECIO_HORA
    aviso(f"Conectado {segundos / 60:.1f} min, coste aproximado {coste:.4f} $.")
    if retrasos:
        aviso(f"Retraso desde que acaba la frase hasta su traducción completa: "
              f"mediana {statistics.median(retrasos):.1f} s, "
              f"máximo {max(retrasos):.1f} s ({len(retrasos)} frases).")


def main() -> None:
    parser = argparse.ArgumentParser(prog="traductor", description=__doc__)
    parser.add_argument("--original", action="store_true", help="muestra también el inglés")
    parser.add_argument("--salida", help="salida de audio concreta (por defecto, la del sistema)")
    parser.add_argument("--pausa", type=int, default=30, metavar="SEG",
                        help="segundos de silencio antes de desconectar (por defecto, 30)")
    opciones = parser.parse_args()
    clave = leer_clave()
    sesiones: list[Sesion] = []
    try:
        asyncio.run(traducir(opciones, clave, sesiones))
    except KeyboardInterrupt:
        print()
    except Exception as error:
        resumen(sesiones)
        sys.exit(f"Error: {error}")
    resumen(sesiones)


if __name__ == "__main__":
    main()
