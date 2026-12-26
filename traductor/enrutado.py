"""Salida virtual que separa el audio original de la voz traducida.

Las aplicaciones suenan en la salida virtual, que se captura y se reenvía
bajita a los auriculares. La voz va directa a los auriculares, así que nunca
se captura a sí misma. Al morir el proceso, la salida virtual desaparece y
PipeWire devuelve las aplicaciones a la salida real.
"""

import asyncio
import json
import re

from .captura import APARTE, CON_NOSOTROS, cerrar_proceso

ENTRADA = "traductor-entrada"
ORIGINAL = "traductor-original"
LLAMADA = "traductor-llamada"
MICROFONO = "traductor-microfono"


async def _ejecutar(*orden: str) -> str:
    proceso = await asyncio.create_subprocess_exec(
        *orden, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, **APARTE)
    salida, error = await proceso.communicate()
    if proceso.returncode:
        raise RuntimeError(f"{orden[0]}: {(error or salida).decode(errors='replace').strip()}")
    return salida.decode()


async def _predeterminado(cual: str, falta: str) -> str:
    texto = await _ejecutar("wpctl", "inspect", cual)
    encontrado = re.search(r'node\.name = "([^"]+)"', texto)
    if not encontrado:
        raise RuntimeError(falta)
    return encontrado[1]


async def salida_predeterminada() -> str:
    return await _predeterminado("@DEFAULT_AUDIO_SINK@", "No hay ninguna salida de audio.")


async def microfono_predeterminado() -> str:
    return await _predeterminado("@DEFAULT_AUDIO_SOURCE@", "No hay ningún micrófono.")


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
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, **APARTE)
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


class MicrofonoVirtual:
    """Lo que se reproduce en `LLAMADA` sale por un micrófono que eligen las aplicaciones."""

    def __init__(self) -> None:
        self._proceso = None

    @property
    def vivo(self) -> bool:
        return self._proceso is not None and self._proceso.returncode is None

    async def abrir(self) -> None:
        if MICROFONO in await nodos():
            raise RuntimeError("Ya hay otro modo llamada abierto.")
        # Prioridad mínima: nunca deben pasar a ser los dispositivos predeterminados.
        comunes = "audio.position=[ MONO ] priority.session=1 state.restore-props=false"
        self._proceso = await asyncio.create_subprocess_exec(
            *CON_NOSOTROS, "pw-loopback", "--name", "traductor-llamada",
            "--capture-props",
            f"{{ media.class=Audio/Sink node.name={LLAMADA} "
            f'node.description="Traductor (interno, no usar)" {comunes} }}',
            "--playback-props",
            f"{{ media.class=Audio/Source node.name={MICROFONO} "
            f'node.description="Traductor (micrófono)" {comunes} }}',
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, **APARTE)
        try:
            for _ in range(40):
                if {LLAMADA, MICROFONO} <= (await nodos()).keys():
                    return
                await asyncio.sleep(0.05)
            raise RuntimeError("PipeWire no creó el micrófono virtual.")
        except BaseException:
            await self.cerrar()
            raise

    async def cerrar(self) -> None:
        if self._proceso is not None:
            await cerrar_proceso(self._proceso)
            self._proceso = None
