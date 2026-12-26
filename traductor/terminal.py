"""Modo sin ventana: subtítulos en la terminal."""

import asyncio
import shutil
import signal
import statistics
import sys

from .config import Config, coste
from .conversacion import Conversacion
from .motor import Motor
from .soniox import Subtitulo


class Pantalla:
    def __init__(self, con_original: bool):
        self.con_original = con_original
        self.interactiva = sys.stdout.isatty()

    def mostrar(self, sub: Subtitulo) -> None:
        if sub.terminado:
            self.limpiar()
            if self.con_original and sub.traducido and sub.original:
                print(f"\033[2m{sub.original}\033[0m" if self.interactiva
                      else f"[en] {sub.original}")
            print(sub.firme, flush=True)
        elif self.interactiva:
            ancho = shutil.get_terminal_size().columns - 1
            self.limpiar()
            print((sub.firme + sub.provisional).strip()[-ancho:], end="", flush=True)

    def limpiar(self) -> None:
        if self.interactiva:
            print("\r\033[K", end="")


def aviso(texto: str) -> None:
    print(f"· {texto}", file=sys.stderr, flush=True)


def resumen(motor: Motor) -> None:
    segundos = sum(s.segundos for s in motor.sesiones if s.conectada)
    retrasos = [r for s in motor.sesiones for r in s.retrasos]
    aviso(f"Conectado {segundos / 60:.1f} min, coste aproximado {coste(segundos):.4f} $.")
    if retrasos:
        aviso(f"Retraso desde que acaba la frase hasta su traducción completa: "
              f"mediana {statistics.median(retrasos):.1f} s, "
              f"máximo {max(retrasos):.1f} s ({len(retrasos)} frases).")


def ejecutar(config: Config, salida: str | None, guardar: bool = False) -> None:
    motor = Motor(config, Pantalla(config.con_original).mostrar,
                  lambda _estado, detalle: aviso(detalle), salida)

    conversacion = Conversacion(al_fallar=aviso)
    if guardar:
        motor.al_hablar = lambda bloque: conversacion.anotar("Audio", bloque)
        aviso("Guardando la conversación. Avisa a los demás si es una llamada.")

    async def principal() -> None:
        bucle = asyncio.get_running_loop()
        for senal in (signal.SIGINT, signal.SIGTERM):
            bucle.add_signal_handler(senal, motor.detener)
        await motor.ejecutar()

    aviso("Ctrl+C para salir.")
    try:
        asyncio.run(principal())
    except Exception as error:
        sys.exit(f"Error: {error}")
    finally:
        conversacion.cerrar()
        resumen(motor)
        if conversacion.ruta:
            aviso(f"Conversación guardada en {conversacion.ruta}")
