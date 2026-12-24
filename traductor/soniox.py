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


def frase_completa(texto: str) -> bool:
    """Tras un número hay que esperar a lo siguiente: puede ser "3.5"."""
    return texto.endswith(FIN_DE_FRASE) and not texto[-2:-1].isdigit()


class ErrorSoniox(Exception):
    def __init__(self, codigo, mensaje: str):
        super().__init__({
            401: "Soniox no reconoce la clave. Revísala en Ajustes, pestaña Soniox.",
            402: "Sin crédito en Soniox, o límite de gasto alcanzado. "
                 "Recarga desde Ajustes, pestaña Soniox.",
        }.get(codigo, f"Soniox devolvió un error {codigo}: {mensaje}"))
        self.codigo = codigo


@dataclass
class Subtitulo:
    """Estado del segmento actual. Lo provisional puede cambiar; lo firme no."""

    firme: str = ""
    provisional: str = ""
    original: str = ""  # Frase original, solo con `terminado`.
    transcripcion: str = ""  # Últimas palabras oídas, sin cortar por frases.
    terminado: bool = False
    traducido: bool = False  # False si el audio ya estaba en español.


@dataclass
class Sesion:
    """Una conexión con Soniox, desde que hay sonido hasta que se cierra."""

    clave: str
    al_actualizar: Callable[[Subtitulo], None]
    idioma: str = "es"
    ajustes: dict = field(default_factory=dict)
    retrasos: list[float] = field(default_factory=list)
    segundos: float = 0.0
    conectada: bool = False
    abierta_desde: float | None = None

    async def ejecutar(self, cola: asyncio.Queue) -> None:
        """Envía los bloques de `cola` hasta recibir None y procesa las respuestas."""
        inicio = time.monotonic()
        try:
            async with connect(
                URL, additional_headers={"Authorization": f"Bearer {self.clave}"}
            ) as ws:
                inicio, self.conectada = time.monotonic(), True
                self.abierta_desde = inicio
                await ws.send(json.dumps({
                    "model": MODELO,
                    "audio_format": "pcm_s16le",
                    "sample_rate": FRECUENCIA,
                    "num_channels": 1,
                    "language_hints": ["en", "es"],
                    "enable_endpoint_detection": True,
                    "translation": {"type": "one_way", "target_language": self.idioma},
                    **self.ajustes,
                }))
                async with asyncio.TaskGroup() as tareas:
                    envio = tareas.create_task(self._enviar(ws, cola))
                    await self._recibir(ws)
                    envio.cancel()
        finally:
            self.segundos = time.monotonic() - inicio
            self.abierta_desde = None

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
        firme = original = transcripcion = ""
        traducido = False
        fin_oido = 0
        originales: deque[tuple[int, str]] = deque()  # (fin en ms, frase) sin traducir aún.

        def cerrar_frase() -> None:
            nonlocal firme, traducido
            frase = ""
            if originales:
                fin_ms, frase = originales.popleft()
                self.retrasos.append(time.monotonic() - self._origen - fin_ms / 1000)
            self.al_actualizar(Subtitulo(
                firme.strip(), "", frase.strip(), transcripcion, True, traducido))
            firme, traducido = "", False

        async for mensaje in ws:
            respuesta = json.loads(mensaje)
            if respuesta.get("error_code"):
                raise ErrorSoniox(respuesta["error_code"], respuesta.get("error_message", ""))
            provisional = oido_provisional = ""
            for token in respuesta.get("tokens", []):
                texto = token["text"]
                if texto == "<end>":
                    if firme:
                        cerrar_frase()
                    originales.clear()
                    original = ""
                    continue
                estado = token.get("translation_status", "none")
                if estado != "translation":
                    if token["is_final"]:
                        if texto[:1].isspace() and original.endswith(FIN_DE_FRASE):
                            originales.append((fin_oido, original))
                            original = ""
                        original += texto
                        transcripcion = (transcripcion + texto)[-300:]
                        fin_oido = token.get("end_ms", fin_oido)
                        if frase_completa(original):
                            originales.append((fin_oido, original))
                            original = ""
                    else:
                        oido_provisional += texto
                # "none" es audio que ya está en español: se muestra tal cual.
                if estado in ("translation", "none"):
                    if not token["is_final"]:
                        provisional += texto
                        continue
                    if texto[:1].isspace() and firme.endswith(FIN_DE_FRASE):
                        cerrar_frase()
                    firme += texto
                    traducido = traducido or estado == "translation"
                    if frase_completa(firme):
                        cerrar_frase()
            if firme or provisional or oido_provisional or transcripcion:
                self.al_actualizar(Subtitulo(
                    firme.lstrip(), provisional, transcripcion=transcripcion + oido_provisional,
                    traducido=traducido))
            if respuesta.get("finished"):
                if firme:
                    cerrar_frase()
                return
        raise ConnectionError("Soniox cerró la conexión sin avisar.")
