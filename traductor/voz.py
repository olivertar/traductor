"""Lectura en voz alta de las frases traducidas con Piper."""

import asyncio
import time
from collections import deque

from .captura import CON_NOSOTROS, cerrar_proceso
from .config import CARPETA_VOCES, VOCES

RETRASO_MAXIMO = 10.0  # Segundos en espera a partir de los que una frase se salta.


def _cargar(nombre: str):
    from piper_tts import PiperVoice
    from piper_tts.download_voices import download_voice

    modelo, _ = VOCES[nombre]
    ruta = CARPETA_VOCES / f"{modelo}.onnx"
    if not ruta.exists() or not ruta.with_suffix(".onnx.json").exists():
        CARPETA_VOCES.mkdir(exist_ok=True)
        download_voice(modelo, CARPETA_VOCES)
    return PiperVoice.load(ruta)


def duracion_relativa(espera: float) -> float:
    """Cuanto más atrasada va la voz, más rápido lee (1 = velocidad normal)."""
    if espera > 5:
        return 0.55
    if espera > 2.5:
        return 0.65
    if espera > 1:
        return 0.75
    return 0.85


class Lector:
    """Reproduce frases en orden, directamente en `destino`."""

    def __init__(self, nombre: str, destino: str, volumen: int):
        self.nombre, self.destino, self.volumen = nombre, destino, volumen
        self.saltadas = 0
        self.esperas: deque[float] = deque(maxlen=500)
        self._pendientes: deque[tuple[float, str]] = deque()
        self._aviso = asyncio.Event()

    def decir(self, texto: str) -> None:
        if any(c.isalnum() for c in texto):
            self._pendientes.append((time.monotonic(), texto))
            self._aviso.set()

    def _siguiente(self) -> tuple[float, str] | None:
        ahora = time.monotonic()
        while len(self._pendientes) > 1 and ahora - self._pendientes[0][0] > RETRASO_MAXIMO:
            self._pendientes.popleft()
            self.saltadas += 1
        return self._pendientes.popleft() if self._pendientes else None

    async def ejecutar(self) -> None:
        voz = await asyncio.to_thread(_cargar, self.nombre)
        _, hablante = VOCES[self.nombre]
        proceso = await asyncio.create_subprocess_exec(
            *CON_NOSOTROS, "pw-cat", "--playback", "--raw", "--format", "s16",
            "--rate", str(voz.config.sample_rate), "--channels", "1", "--latency", "50ms",
            "--target", self.destino,
            # Sin destino alternativo: nunca debe acabar en la salida que se captura.
            "--properties", "{ node.name=traductor-voz node.dont-fallback=true "
                            "node.linger=true state.restore-props=false }",
            "-", stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        hasta = 0.0  # Momento en que termina lo ya enviado.
        try:
            while True:
                self._aviso.clear()
                frase = self._siguiente()
                if frase is None:
                    await self._aviso.wait()
                    continue
                espera = time.monotonic() - frase[0]
                audio = await asyncio.to_thread(
                    self._sintetizar, voz, frase[1], hablante, duracion_relativa(espera))
                self.esperas.append(max(hasta, time.monotonic()) - frase[0])
                proceso.stdin.write(audio)
                await proceso.stdin.drain()
                duracion = len(audio) / 2 / voz.config.sample_rate
                hasta = max(hasta, time.monotonic()) + duracion
                # Se despierta un poco antes del final para encadenar sin huecos.
                await asyncio.sleep(max(0, hasta - time.monotonic() - 0.6))
        finally:
            await cerrar_proceso(proceso)

    def _sintetizar(self, voz, texto: str, hablante: int | None, duracion: float) -> bytes:
        from piper_tts import SynthesisConfig

        ajustes = SynthesisConfig(
            speaker_id=hablante, length_scale=duracion, volume=self.volumen / 100)
        return b"".join(t.audio_int16_bytes for t in voz.synthesize(texto, ajustes))
