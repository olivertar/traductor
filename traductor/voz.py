"""Lectura en voz alta de las frases traducidas con Piper."""

import asyncio
import time
from collections import deque

import numpy as np

from .captura import CON_NOSOTROS, cerrar_proceso
from .config import CARPETA_VOCES, VOCES, Config

RETRASO_MAXIMO = 10.0  # Segundos en espera a partir de los que una frase se salta.


def _cargar(nombre: str):
    from piper_tts import PiperVoice
    from piper_tts.download_voices import download_voice

    modelo, _ = VOCES[nombre]
    ruta = CARPETA_VOCES / f"{modelo}.onnx"
    if not ruta.exists() or not ruta.with_suffix(".onnx.json").exists():
        CARPETA_VOCES.mkdir(parents=True, exist_ok=True)
        download_voice(modelo, CARPETA_VOCES)
    return PiperVoice.load(ruta)


def aceleracion(espera: float) -> float:
    """Cuanto más atrasada va la voz, más rápido lee (1 = velocidad elegida)."""
    return 1 + min(max(espera - 0.5, 0) * 0.1, 0.35)


def sin_silencios(audio: bytes, frecuencia: int, pausa_final: float) -> bytes:
    """Quita el silencio que Piper añade en los extremos (hasta 0,5 s por frase)."""
    muestras = np.frombuffer(audio, dtype=np.int16)
    sonoras = np.flatnonzero(np.abs(muestras.astype(np.int32)) > 400)
    if not len(sonoras):
        return b""
    margen = int(0.03 * frecuencia)
    inicio = max(0, sonoras[0] - margen)
    fin = sonoras[-1] + margen
    return muestras[inicio:fin].tobytes() + bytes(2 * int(pausa_final * frecuencia))


class Lector:
    """Reproduce frases en orden, directamente en `destino`.

    El volumen y la velocidad de `config` se aplican desde la frase siguiente.
    """

    def __init__(self, config: Config, destino: str):
        self.config, self.nombre, self.destino = config, config.voz, destino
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
        if not self._pendientes:
            return None
        # Lo acumulado se lee de una vez: suena más natural y sin pausas de más.
        llegada = self._pendientes[0][0]
        texto = " ".join(t.strip() for _, t in self._pendientes)
        self._pendientes.clear()
        return llegada, texto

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
                    self._sintetizar, voz, frase[1], hablante, espera)
                # Se calcula antes de escribir, porque drain() espera a que suene parte.
                inicio = max(hasta, time.monotonic())
                hasta = inicio + len(audio) / 2 / voz.config.sample_rate
                self.esperas.append(inicio - frase[0])
                proceso.stdin.write(audio)
                await proceso.stdin.drain()
                # Se despierta un poco antes del final para encadenar sin huecos.
                await asyncio.sleep(max(0, hasta - time.monotonic() - 0.6))
        finally:
            await cerrar_proceso(proceso)

    def _sintetizar(self, voz, texto: str, hablante: int | None, espera: float) -> bytes:
        from piper_tts import SynthesisConfig

        ritmo = self.config.velocidad_voz / 100
        if self.config.acelerar_voz:
            ritmo *= aceleracion(espera)
        ajustes = SynthesisConfig(
            speaker_id=hablante, length_scale=1 / ritmo, volume=self.config.volumen_voz / 100)
        audio = b"".join(t.audio_int16_bytes for t in voz.synthesize(texto, ajustes))
        pausa = 0.1 if texto.rstrip().endswith((".", "?", "!", "…")) else 0.05
        return sin_silencios(audio, voz.config.sample_rate, pausa)
