"""Captura de audio mediante PipeWire: lo que suena en el PC.

El micrófono solo se captura en el modo llamada, que lo pide de forma expresa.
"""

import array
import asyncio
from collections.abc import AsyncIterator

FRECUENCIA = 16_000
MS_BLOQUE = 100
BYTES_BLOQUE = FRECUENCIA * 2 * MS_BLOQUE // 1000
ESPERA_MICROFONO = 5  # Segundos sin recibir nada.

# Si el programa muere de golpe, el sistema cierra también sus procesos de audio.
CON_NOSOTROS = ("setpriv", "--pdeathsig", "TERM", "--")
# Ctrl+C en la terminal llega a todo su grupo: sin esto, el audio moriría antes de poder
# devolver la salida predeterminada a su sitio.
APARTE = {"start_new_session": True}


async def cerrar_proceso(proceso: asyncio.subprocess.Process) -> None:
    if proceso.returncode is None:
        proceso.terminate()
        try:
            await asyncio.wait_for(proceso.wait(), 2)
        except TimeoutError:
            proceso.kill()
            await proceso.wait()


async def capturar(salida: str | None = None, microfono: str | None = None) -> AsyncIterator[bytes]:
    """Entrega bloques PCM s16le mono de 100 ms de la salida de audio.

    Sin `salida`, sigue la salida predeterminada del sistema. Con `microfono` captura
    esa entrada en lugar de una salida.
    """
    # Sin stream.capture.sink PipeWire grabaría el micrófono.
    # Sin node.linger, dont-fallback falla con micrófonos reales ("defined target not found").
    propiedades = ("node.name=traductor-microfono-captura node.dont-fallback=true "
                   "node.linger=true" if microfono
                   else "stream.capture.sink=true node.name=traductor-captura")
    orden = [
        *CON_NOSOTROS, "pw-record", "--raw", "--format", "s16",
        "--rate", str(FRECUENCIA), "--channels", "1",
        "--latency", "50ms",
        "--properties", f"{{ {propiedades} }}",
    ]
    if microfono or salida:
        orden += ["--target", microfono or salida]
    proceso = await asyncio.create_subprocess_exec(
        *orden, "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, **APARTE,
    )
    try:
        while True:
            try:
                # Una salida puede callar sin límite; un micrófono conectado siempre envía.
                async with asyncio.timeout(ESPERA_MICROFONO if microfono else None):
                    bloque = await proceso.stdout.readexactly(BYTES_BLOQUE)
            except TimeoutError:
                raise RuntimeError("El micrófono no responde. Comprueba que está conectado.") from None
            except asyncio.IncompleteReadError:
                error = (await proceso.stderr.read()).decode(errors="replace").strip()
                raise RuntimeError(f"La captura de audio se detuvo. {error}") from None
            yield bloque
    finally:
        await cerrar_proceso(proceso)


def hay_sonido(bloque: bytes, umbral: int = 60) -> bool:
    muestras = array.array("h", bloque)
    return max(max(muestras), -min(muestras)) > umbral
