"""Une captura, traducción y voz. No sabe nada de la interfaz."""

import asyncio
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Callable

from .captura import MS_BLOQUE, capturar, hay_sonido
from .config import Config, anotar_consumo, leer_clave
from .enrutado import ENTRADA, SalidaVirtual, nodos
from .soniox import Bloque, ErrorSoniox, Sesion, Subtitulo
from .voz import Lector

BLOQUES_PREVIOS = 5  # Medio segundo, para no perder la primera palabra.
MINIMO_FRAGMENTO = 20  # Letras a partir de las que la voz lee sin esperar al punto.
ERRORES_PERMANENTES = {400, 401, 402, 403}


def _error_real(error: BaseException) -> BaseException:
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return error


def _codigo(error: BaseException) -> int | None:
    respuesta = getattr(error, "response", None)
    return getattr(error, "codigo", None) or getattr(respuesta, "status_code", None)


class Motor:
    """Estados: esperando, traduciendo, pausa, reconectando y aviso."""

    idioma = "es"
    umbral = 60  # Pico a partir del que un bloque cuenta como sonido.

    def __init__(
        self,
        config: Config,
        al_subtitular: Callable[[Subtitulo], None],
        al_cambiar: Callable[[str, str], None] = lambda estado, detalle: None,
        salida: str | None = None,
    ):
        self.config = config
        self.al_subtitular = al_subtitular
        self.al_cambiar = al_cambiar
        self.salida = salida
        self.al_hablar: Callable[[Bloque], None] = lambda bloque: None
        self.sesiones: list[Sesion] = []
        self.lector: Lector | None = None
        self._cola: asyncio.Queue | None = None
        self._tarea: asyncio.Task | None = None
        self._bucle: asyncio.AbstractEventLoop | None = None
        self._parar: asyncio.Event | None = None
        self._cambio: asyncio.Event | None = None
        self._virtual = SalidaVirtual()
        self._leido = 0  # Letras de la frase actual que ya se mandaron leer.

    def segundos_en_curso(self) -> float:
        """Duración de la conexión abierta ahora mismo, si la hay."""
        desde = self.sesiones[-1].abierta_desde if self.sesiones else None
        return time.monotonic() - desde if desde else 0.0

    # Estos dos métodos se pueden llamar desde otro hilo.
    def detener(self) -> None:
        self._desde_fuera(lambda: self._parar.set())

    def aplicar_config(self) -> None:
        """Avisa de que cambió la voz o los volúmenes."""
        self._desde_fuera(lambda: self._cambio.set())

    def _desde_fuera(self, accion: Callable[[], None]) -> None:
        if self._bucle and not self._bucle.is_closed():
            self._bucle.call_soon_threadsafe(accion)

    async def ejecutar(self) -> None:
        self._bucle = asyncio.get_running_loop()
        self._parar, self._cambio = asyncio.Event(), asyncio.Event()
        clave = leer_clave()
        parada = asyncio.create_task(self._parar.wait())
        try:
            while not self._parar.is_set():
                # Cambiar de modo de voz obliga a capturar de otra salida.
                await self._tramo(clave, parada)
        finally:
            parada.cancel()
            await self._cerrar_sesion()

    async def _tramo(self, clave: str, parada: asyncio.Task) -> None:
        self._cambio.clear()
        voz, tarea_voz, salida = None, None, self.salida
        elegida = (self.config.con_voz, self.config.voz)
        try:
            if self.config.con_voz:
                try:
                    await self._virtual.abrir(self.config.volumen_original, self.salida)
                    salida = ENTRADA
                    voz = Lector(self.config, self._virtual.real)
                    tarea_voz = asyncio.create_task(voz.ejecutar())
                except RuntimeError as error:
                    self._sin_voz(error)
                    return
            self.lector = voz
            escucha = asyncio.create_task(self._escuchar(clave, salida))
            try:
                while True:
                    cambio = asyncio.create_task(self._cambio.wait())
                    esperadas = {t for t in (escucha, parada, cambio, tarea_voz) if t}
                    await asyncio.wait(
                        esperadas, timeout=2, return_when=asyncio.FIRST_COMPLETED)
                    cambio.cancel()
                    if escucha.done():
                        escucha.result()
                    if parada.done():
                        return
                    if tarea_voz and tarea_voz.done():
                        self._sin_voz(tarea_voz.exception())
                        return
                    if voz and not await self._salida_intacta():
                        self._sin_voz("cambió la salida de audio")
                        return
                    if self._cambio.is_set():
                        self._cambio.clear()
                        if elegida != (self.config.con_voz, self.config.voz):
                            return
                        if voz:
                            await self._virtual.volumen(self.config.volumen_original)
            finally:
                escucha.cancel()
                await asyncio.gather(escucha, return_exceptions=True)
        finally:
            self.lector = None
            if tarea_voz:
                tarea_voz.cancel()
                await asyncio.gather(tarea_voz, return_exceptions=True)
            await self._virtual.cerrar()

    async def _salida_intacta(self) -> bool:
        return self._virtual.viva and self._virtual.real in await nodos()

    def _sin_voz(self, motivo) -> None:
        self.config.con_voz = False
        self.al_cambiar("aviso", f"Voz desactivada: {motivo}")

    def _recibir(self, subtitulo: Subtitulo) -> None:
        self.al_subtitular(subtitulo)
        if self.lector and subtitulo.traducido:
            resto = subtitulo.firme[self._leido:]
            if subtitulo.terminado:
                self.lector.decir(resto)
            elif pausas := [m.end() for m in re.finditer(r"[,;:]\s", resto)]:
                if pausas[-1] >= MINIMO_FRAGMENTO:
                    self.lector.decir(resto[:pausas[-1]])
                    self._leido += pausas[-1]
        if subtitulo.terminado:
            self._leido = 0

    def _capturar(self, salida: str | None) -> AsyncIterator[bytes]:
        return capturar(salida)

    async def _escuchar(self, clave: str, salida: str | None) -> None:
        previos: deque[bytes] = deque(maxlen=BLOQUES_PREVIOS)
        callados = fallos = 0
        reintento = 0.0
        if self._cola is None:
            self.al_cambiar("esperando", "Esperando sonido")
        captura = self._capturar(salida)
        try:
            async for bloque in captura:
                sonido = hay_sonido(bloque, self.umbral)
                callados = 0 if sonido else callados + 1

                if self._tarea and self._tarea.done():
                    error = self._tarea.exception()
                    self._tarea = self._cola = None
                    if error:
                        error = _error_real(error)
                        if (codigo := _codigo(error)) in ERRORES_PERMANENTES:
                            if isinstance(error, ErrorSoniox):
                                raise error
                            raise ErrorSoniox(codigo, str(error))
                        fallos += 1
                        espera = min(2 ** (fallos - 1), 30)
                        reintento = time.monotonic() + espera
                        self.al_cambiar(
                            "reconectando", f"Sin conexión, reintento en {espera} s ({error})")

                if self._cola is None:
                    previos.append(bloque)
                    if sonido and self._tarea is None and time.monotonic() >= reintento:
                        self._abrir_sesion(clave, previos)
                        previos.clear()
                    continue

                self._cola.put_nowait(bloque)
                if self.sesiones[-1].retrasos:
                    fallos = 0
                if callados * MS_BLOQUE >= self.config.pausa * 1000:
                    self._cola.put_nowait(None)
                    self._cola = None
                    self.al_cambiar("pausa", "En pausa por silencio, sin coste")
        finally:
            await captura.aclose()

    def _abrir_sesion(self, clave: str, previos: deque[bytes]) -> None:
        self._cola = asyncio.Queue()
        for bloque in previos:
            self._cola.put_nowait(bloque)
        sesion = Sesion(clave, self._recibir, self.idioma, self.al_hablar)
        self.sesiones.append(sesion)
        self._leido = 0
        self._tarea = asyncio.create_task(self._ejecutar_sesion(sesion, self._cola))
        self.al_cambiar("traduciendo", "Traduciendo")

    async def _ejecutar_sesion(self, sesion: Sesion, cola: asyncio.Queue) -> None:
        try:
            await sesion.ejecutar(cola)
        finally:
            if sesion.conectada:
                anotar_consumo(sesion.segundos)

    async def _cerrar_sesion(self) -> None:
        if self._tarea and not self._tarea.done():
            if self._cola:
                self._cola.put_nowait(None)
            await asyncio.wait({self._tarea}, timeout=4)
            self._tarea.cancel()
            await asyncio.gather(self._tarea, return_exceptions=True)
        self._tarea = self._cola = None
