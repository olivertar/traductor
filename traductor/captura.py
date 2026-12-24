"""Captura de lo que suena en el PC mediante PipeWire (nunca el micrófono)."""

import array
import asyncio
from collections.abc import AsyncIterator

FRECUENCIA = 16_000
MS_BLOQUE = 100
BYTES_BLOQUE = FRECUENCIA * 2 * MS_BLOQUE // 1000


async def capturar(salida: str | None = None) -> AsyncIterator[bytes]:
    """Entrega bloques PCM s16le mono de 100 ms de la salida de audio.

    Sin `salida`, sigue la salida predeterminada del sistema.
    """
    orden = [
        "pw-record", "--raw", "--format", "s16",
        "--rate", str(FRECUENCIA), "--channels", "1",
        "--latency", "50ms",
        # Sin esta propiedad PipeWire grabaría el micrófono.
        "--properties", "{ stream.capture.sink=true node.name=traductor-captura }",
    ]
    if salida:
        orden += ["--target", salida]
    proceso = await asyncio.create_subprocess_exec(
        *orden, "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        while True:
            try:
                yield await proceso.stdout.readexactly(BYTES_BLOQUE)
            except asyncio.IncompleteReadError:
                error = (await proceso.stderr.read()).decode(errors="replace").strip()
                raise RuntimeError(f"La captura de audio se detuvo. {error}") from None
    finally:
        if proceso.returncode is None:
            proceso.terminate()
            await proceso.wait()


def hay_sonido(bloque: bytes, umbral: int = 60) -> bool:
    muestras = array.array("h", bloque)
    return max(max(muestras), -min(muestras)) > umbral
