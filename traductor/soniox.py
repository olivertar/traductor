"""Cliente de transcripción y traducción en tiempo real de Soniox."""

import asyncio
import json
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from websockets.asyncio.client import connect

from .captura import FRECUENCIA, MS_BLOQUE

URL = "wss://stt-rt.soniox.com/transcribe-websocket"
MODELO = "stt-rt-v6"
FIN_DE_FRASE = (".", "?", "!", "…")


class ErrorSoniox(Exception):
    def __init__(self, codigo, mensaje: str):
        super().__init__(f"Soniox devolvió un error {codigo}: {mensaje}")
        self.codigo = codigo


@dataclass
class Subtitulo:
    """Estado del segmento actual. Lo provisional puede cambiar; lo firme no."""

    firme: str = ""
    provisional: str = ""
    original: str = ""
    terminado: bool = False


@dataclass
class Sesion:
    """Una conexión con Soniox, desde que hay sonido hasta que se cierra."""

    clave: str
    al_actualizar: Callable[[Subtitulo], None]
    idioma: str = "es"
    retrasos: list[float] = field(default_factory=list)
    segundos: float = 0.0

    async def ejecutar(self, cola: asyncio.Queue) -> None:
        """Envía los bloques de `cola` hasta recibir None y procesa las respuestas."""
        inicio = time.monotonic()
        try:
            async with connect(
                URL, additional_headers={"Authorization": f"Bearer {self.clave}"}
            ) as ws:
                await ws.send(json.dumps({
                    "model": MODELO,
                    "audio_format": "pcm_s16le",
                    "sample_rate": FRECUENCIA,
                    "num_channels": 1,
                    "language_hints": ["en", "es"],
                    "enable_endpoint_detection": True,
                    "translation": {"type": "one_way", "target_language": self.idioma},
                }))
                async with asyncio.TaskGroup() as tareas:
                    envio = tareas.create_task(self._enviar(ws, cola))
                    await self._recibir(ws)
                    envio.cancel()
        finally:
            self.segundos = time.monotonic() - inicio

    async def _enviar(self, ws, cola: asyncio.Queue) -> None:
        self._origen = None
        while True:
            try:
                bloque = await asyncio.wait_for(cola.get(), timeout=5)
            except TimeoutError:
                await ws.send('{"type": "keepalive"}')
                continue
            if bloque is None:
                await ws.send("")  # Un mensaje de texto vacío pide el cierre.
                return
            if self._origen is None:
                atrasados = cola.qsize() + 1
                self._origen = time.monotonic() - atrasados * MS_BLOQUE / 1000
            await ws.send(bloque)

    async def _recibir(self, ws) -> None:
        firme = original = ""
        finales_ms: deque[int] = deque()  # Fin de cada frase original sin traducir aún.

        def cerrar_frase() -> None:
            nonlocal firme, original
            if finales_ms:
                self.retrasos.append(
                    time.monotonic() - self._origen - finales_ms.popleft() / 1000
                )
            self.al_actualizar(Subtitulo(firme, "", original, True))
            firme = original = ""

        async for mensaje in ws:
            respuesta = json.loads(mensaje)
            if respuesta.get("error_code"):
                raise ErrorSoniox(respuesta["error_code"], respuesta.get("error_message", ""))
            provisional = original_provisional = ""
            for token in respuesta.get("tokens", []):
                texto = token["text"]
                if texto == "<end>":
                    if firme:
                        cerrar_frase()
                    finales_ms.clear()
                    continue
                estado = token.get("translation_status", "none")
                # "none" es audio que ya está en español: se muestra tal cual.
                if estado in ("translation", "none"):
                    if token["is_final"]:
                        # El espacio distingue un fin de frase de "3.5".
                        if texto[:1].isspace() and firme.endswith(FIN_DE_FRASE):
                            cerrar_frase()
                        firme += texto
                    else:
                        provisional += texto
                if estado != "translation":
                    if token["is_final"]:
                        original += texto
                        if texto.endswith(FIN_DE_FRASE) and "end_ms" in token:
                            finales_ms.append(token["end_ms"])
                    else:
                        original_provisional += texto
            if firme or provisional or original or original_provisional:
                self.al_actualizar(
                    Subtitulo(firme, provisional, original + original_provisional)
                )
            if respuesta.get("finished"):
                if firme:
                    cerrar_frase()
                return
        raise ConnectionError("Soniox cerró la conexión sin avisar.")
