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
    "nivel 1": {"endpoint_latency_adjustment_level": 1, "max_endpoint_delay_ms": 1500},
    "nivel 2": {"endpoint_latency_adjustment_level": 2, "max_endpoint_delay_ms": 1000},
    "nivel 3": {"endpoint_latency_adjustment_level": 3, "max_endpoint_delay_ms": 500},
}


def leer(ruta: str) -> bytes:
    with wave.open(ruta) as w:
        origen = array.array("h", w.readframes(w.getnframes()))
        paso = w.getframerate() / FRECUENCIA
    total = int(len(origen) / paso)
    return array.array("h", (origen[int(i * paso)] for i in range(total))).tobytes()


async def medir(nombre: str, ajustes: dict, audio: bytes, clave: str) -> str:
    frases, primeras = [], []
    inicio = time.monotonic()

    def recibir(sub):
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
            f"{len(r)} frases, primera palabra {primeras[0]:.2f} s\n   " + "\n   ".join(frases))


async def principal(ruta: str) -> None:
    audio, clave = leer(ruta), leer_clave()
    for texto in await asyncio.gather(
        *(medir(n, a, audio, clave) for n, a in CONFIGURACIONES.items())
    ):
        print(texto)


if __name__ == "__main__":
    asyncio.run(principal(sys.argv[1]))
