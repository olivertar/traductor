"""Salida virtual que separa el audio original de la voz traducida.

Las aplicaciones suenan en la salida virtual, que se captura y se reenvía
bajita a los auriculares. La voz va directa a los auriculares, así que nunca
se captura a sí misma. Al morir el proceso, la salida virtual desaparece y
PipeWire devuelve las aplicaciones a la salida real.
"""

import asyncio
import json
import re

from .captura import CON_NOSOTROS, cerrar_proceso

ENTRADA = "traductor-entrada"
ORIGINAL = "traductor-original"


async def _ejecutar(*orden: str) -> str:
    proceso = await asyncio.create_subprocess_exec(
        *orden, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    salida, error = await proceso.communicate()
    if proceso.returncode:
        raise RuntimeError(f"{orden[0]}: {(error or salida).decode(errors='replace').strip()}")
    return salida.decode()


async def salida_predeterminada() -> str:
    texto = await _ejecutar("wpctl", "inspect", "@DEFAULT_AUDIO_SINK@")
    encontrado = re.search(r'node\.name = "([^"]+)"', texto)
    if not encontrado:
        raise RuntimeError("No hay ninguna salida de audio.")
    return encontrado[1]


async def nodos() -> dict[str, int]:
    return {
        props["node.name"]: objeto["id"]
        for objeto in json.loads(await _ejecutar("pw-dump", "Node"))
        if (props := (objeto.get("info") or {}).get("props") or {}).get("node.name")
    }


class SalidaVirtual:
    def __init__(self) -> None:
        self.real = ""
        self._proceso = None

    @property
    def viva(self) -> bool:
        return self._proceso is not None and self._proceso.returncode is None

    async def abrir(self, volumen_original: int, real: str | None = None) -> None:
        """Con `real` (pruebas) no se toca la salida predeterminada del sistema."""
        self.real = real or await salida_predeterminada()
        if self.real == ENTRADA:
            raise RuntimeError("Ya hay otra salida virtual del traductor abierta.")
        self._proceso = await asyncio.create_subprocess_exec(
            *CON_NOSOTROS, "pw-loopback", "--name", "traductor",
            "--capture-props",
            f"{{ media.class=Audio/Sink node.name={ENTRADA} "
            'node.description="Traductor" audio.position=[ FL FR ] state.restore-props=false }',
            "--playback-props",
            f"{{ node.name={ORIGINAL} node.description=\"Traductor (original)\" "
            f"target.object=\"{self.real}\" node.dont-fallback=true node.linger=true "
            "state.restore-props=false }",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            for _ in range(40):
                presentes = await nodos()
                if ENTRADA in presentes and ORIGINAL in presentes:
                    break
                await asyncio.sleep(0.05)
            else:
                raise RuntimeError("PipeWire no creó la salida virtual.")
            # El volumen se baja antes de mover las aplicaciones, para evitar saltos.
            await self.volumen(volumen_original)
            if not real:
                await _ejecutar("wpctl", "set-default", str(presentes[ENTRADA]))
        except BaseException:
            await self.cerrar()
            raise

    async def volumen(self, porcentaje: int) -> None:
        identificador = (await nodos()).get(ORIGINAL)
        if identificador is not None:
            await _ejecutar("wpctl", "set-volume", str(identificador), f"{porcentaje}%")

    async def cerrar(self) -> None:
        if self._proceso is None:
            return
        try:
            real = (await nodos()).get(self.real)
            # Solo se restaura si la predeterminada sigue siendo la nuestra.
            if real is not None and await salida_predeterminada() == ENTRADA:
                await _ejecutar("wpctl", "set-default", str(real))
        except RuntimeError:
            pass
        await cerrar_proceso(self._proceso)
        self._proceso = None
