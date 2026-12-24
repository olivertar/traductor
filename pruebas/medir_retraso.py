"""Compara ajustes de Soniox con el mismo audio, enviado a velocidad real.

Uso: python -m pruebas.medir_retraso audio.wav   (WAV mono de 16 bits)
Consume crédito: la duración del audio por cada configuración.
"""

import array
import asyncio
import statistics
import sys
import time
import wave

from traductor.config import leer_clave
from traductor.captura import BYTES_BLOQUE, FRECUENCIA
from traductor.soniox import Sesion

CONFIGURACIONES = {
    "actual": {},
    "solo inglés": {"language_hints": ["en"], "language_hints_strict": True},
    "dos sentidos": {"translation": {"type": "two_way", "language_a": "en", "language_b": "es"}},
    "sin fin de frase": {"enable_endpoint_detection": False},
    "sensible": {"endpoint_sensitivity": 1.0, "max_endpoint_delay_ms": 500},
}


def leer(ruta: str) -> bytes:
    with wave.open(ruta) as w:
        origen = array.array("h", w.readframes(w.getnframes()))
        paso = w.getframerate() / FRECUENCIA
    total = int(len(origen) / paso)
    return array.array("h", (origen[int(i * paso)] for i in range(total))).tobytes()


async def medir(nombre: str, ajustes: dict, audio: bytes, clave: str) -> str:
    frases, primeras, llegadas = [], [], []
    visto = 0
    inicio = time.monotonic()

    def recibir(sub):
        nonlocal visto
        # Momento medio en que llega cada letra: mide el retraso percibido.
        llegadas.extend([time.monotonic() - inicio] * max(0, len(sub.firme) - visto))
        visto = 0 if sub.terminado else len(sub.firme)
        if sub.terminado:
            frases.append(sub.firme.strip())
        elif not primeras and (sub.firme or sub.provisional):
            primeras.append(time.monotonic() - inicio)

    cola: asyncio.Queue = asyncio.Queue()
    sesion = Sesion(clave, recibir, ajustes=ajustes)
    tarea = asyncio.create_task(sesion.ejecutar(cola))
    for n, i in enumerate(range(0, len(audio) - BYTES_BLOQUE, BYTES_BLOQUE)):
        await asyncio.sleep(max(0, inicio + n * 0.1 - time.monotonic()))
        cola.put_nowait(audio[i:i + BYTES_BLOQUE])
    cola.put_nowait(None)
    await tarea
    r = sesion.retrasos
    return (f"== {nombre}: mediana {statistics.median(r):.2f} s, máximo {max(r):.2f} s, "
            f"{len(r)} frases, primera palabra {primeras[0]:.2f} s, "
            f"llegada media {statistics.mean(llegadas):.2f} s\n   " + "\n   ".join(frases))


async def principal(ruta: str) -> None:
    audio, clave = leer(ruta), leer_clave()
    for texto in await asyncio.gather(
        *(medir(n, a, audio, clave) for n, a in CONFIGURACIONES.items())
    ):
        print(texto)


if __name__ == "__main__":
    asyncio.run(principal(sys.argv[1]))
