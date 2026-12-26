"""Cliente de transcripción y traducción en tiempo real de Soniox."""

import asyncio
import json
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from websockets.asyncio.client import connect

from .captura import FRECUENCIA, MS_BLOQUE

URL = "wss://stt-rt.soniox.com/transcribe-websocket"
MODELO = "stt-rt-v6"
FIN_DE_FRASE = (".", "?", "!", "…")
LETRAS_BLOQUE = 400  # Si nadie hace pausas, el bloque se corta a partir de aquí.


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
class Bloque:
    """Lo dicho entre dos pausas. Se empareja entero: original y traducción no siempre
    tienen las mismas frases."""

    inicio: datetime
    original: str
    traduccion: str
    traducido: bool  # False si ya se habló en `idioma`.
    idioma: str
    idioma_original: str = ""


class Agrupador:
    """Junta los textos firmes de Soniox en bloques. No afecta a los subtítulos."""

    def __init__(self, idioma: str, al_hablar: Callable[[Bloque], None],
                 hora: Callable[[int | None], datetime]):
        self.idioma, self.al_hablar, self.hora = idioma, al_hablar, hora
        self._vaciar()

    def _vaciar(self) -> None:
        self.oido = self.dicho = self.idioma_original = ""
        self.inicio: datetime | None = None
        self.traducido = False

    def anotar(self, token: dict) -> None:
        if token["text"] == "<end>":
            # Sin traducción aún, se espera: puede llegar justo después de la pausa.
            if self.dicho.strip():
                self.cerrar()
            return
        if not token["is_final"]:
            return
        estado = token.get("translation_status", "none")
        if self.inicio is None:
            self.inicio = self.hora(token.get("start_ms", token.get("end_ms")))
        if estado != "translation":
            self.oido += token["text"]
            if estado == "original":
                self.idioma_original = self.idioma_original or token.get("language") or ""
        if estado in ("translation", "none"):
            self.dicho += token["text"]
        if estado == "translation":
            self.traducido = True
            self.idioma_original = self.idioma_original or token.get("source_language") or ""

    def cortar_si_es_largo(self) -> None:
        """Solo donde original y traducción han completado las mismas frases."""
        oido, dicho = self.oido.rstrip(), self.dicho.rstrip()
        if (len(dicho) >= LETRAS_BLOQUE and frase_completa(oido) and frase_completa(dicho)
                and _frases(oido) == _frases(dicho)):
            self.cerrar()

    def cerrar(self) -> None:
        if self.oido.strip() or self.dicho.strip():
            self.al_hablar(Bloque(self.inicio, self.oido.strip(), self.dicho.strip(),
                                  self.traducido, self.idioma, self.idioma_original))
        self._vaciar()


def _frases(texto: str) -> int:
    return len(re.findall(r"[.?!…]+(?=\s|$)", texto))


@dataclass
class Sesion:
    """Una conexión con Soniox, desde que hay sonido hasta que se cierra."""

    clave: str
    al_actualizar: Callable[[Subtitulo], None]
    idioma: str = "es"
    al_hablar: Callable[[Bloque], None] = lambda bloque: None
    ajustes: dict = field(default_factory=dict)
    retrasos: list[float] = field(default_factory=list)
    segundos: float = 0.0
    conectada: bool = False
    abierta_desde: float | None = None
    _origen: float | None = None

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

    def _hora(self, ms: int | None) -> datetime:
        """Hora a la que sonó algo, según su posición en el audio enviado."""
        ahora = datetime.now()
        if ms is None or self._origen is None:
            return ahora
        return ahora - timedelta(
            seconds=max(0.0, time.monotonic() - self._origen - ms / 1000))

    async def _recibir(self, ws) -> None:
        bloques = Agrupador(self.idioma, self.al_hablar, self._hora)
        try:
            await self._procesar(ws, bloques)
        finally:
            bloques.cerrar()  # También tras un corte: lo ya oído no se pierde.

    async def _procesar(self, ws, bloques: Agrupador) -> None:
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
                bloques.anotar(token)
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
            bloques.cortar_si_es_largo()
            if firme or provisional or oido_provisional or transcripcion:
                self.al_actualizar(Subtitulo(
                    firme.lstrip(), provisional, transcripcion=transcripcion + oido_provisional,
                    traducido=traducido))
            if respuesta.get("finished"):
                if firme:
                    cerrar_frase()
                return
        raise ConnectionError("Soniox cerró la conexión sin avisar.")
