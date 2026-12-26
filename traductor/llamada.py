"""Modo llamada (experimental): traduce en los dos sentidos a la vez.

El otro habla en inglés -> voz en español en tus auriculares (el motor de siempre).
Tú hablas en español -> voz en inglés en un micrófono virtual.

Las aplicaciones se redirigen solas a los dispositivos virtuales mientras dura la llamada.
"""

import array
import asyncio
import faulthandler
import signal
import statistics
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import replace

from .captura import BYTES_BLOQUE, capturar
from .config import CARPETA_VOCES, VOCES_INGLESAS, Config, coste
from .conversacion import Conversacion
from .enrutado import LLAMADA, MICROFONO, Desvio, MicrofonoVirtual, microfono_predeterminado
from .motor import Motor
from .soniox import Bloque, Subtitulo
from .voces import preparar
from .voz import Lector

BLOQUES_CALIBRADO = 20
SEGUNDOS_CIERRE = 15  # Si el cierre tarda más, se fuerza.
UMBRAL_MINIMO, UMBRAL_MAXIMO = 300, 3000
OTRO, YO = "Otro", "Yo"
# Preferencias que se pueden cambiar a mitad de la llamada.
EN_VIVO = ("con_voz", "voz", "velocidad_voz", "acelerar_voz", "volumen_original", "volumen_voz",
           "pausa")


def umbral_de_ruido(bloques: list[bytes]) -> int:
    """Nivel por encima del ruido de fondo, para que no mantenga abierta la conexión."""
    picos = [max(map(abs, array.array("h", b))) for b in bloques]
    # La mediana ignora un golpe suelto, como una tecla.
    ruido = statistics.median(picos) if picos else 0
    return int(min(max(ruido * 3, UMBRAL_MINIMO), UMBRAL_MAXIMO))


class MotorMicrofono(Motor):
    """Traduce el micrófono al inglés y lo lee en el micrófono virtual."""

    idioma = "en"
    umbral = UMBRAL_MINIMO

    def __init__(self, config: Config, al_subtitular: Callable[[Subtitulo], None],
                 al_cambiar: Callable[[str, str], None], microfono: str):
        super().__init__(config, al_subtitular, al_cambiar)
        self.microfono = microfono
        self.silenciado = False
        self.voz: Lector | None = None  # Se conserva al terminar, para el resumen.

    async def _capturar(self, _salida: str | None) -> AsyncIterator[bytes]:
        captura = capturar(microfono=self.microfono)
        try:
            async for bloque in captura:
                yield bytes(BYTES_BLOQUE) if self.silenciado else bloque
        finally:
            await captura.aclose()

    def _recibir(self, subtitulo: Subtitulo) -> None:
        # Lo que ya digas en inglés también tiene que oírlo la otra persona.
        super()._recibir(replace(subtitulo, traducido=True))

    async def _tramo(self, clave: str, parada: asyncio.Task) -> None:
        # Sin límite de retraso: saltarse una frase tuya cambiaría lo que dices.
        self.lector = self.voz = Lector(self.config, LLAMADA, retraso_maximo=float("inf"))
        tareas = [asyncio.create_task(self.lector.ejecutar()),
                  asyncio.create_task(self._escuchar(clave, None))]
        try:
            await asyncio.wait({*tareas, parada}, return_when=asyncio.FIRST_COMPLETED)
            for tarea in tareas:
                if tarea.done():
                    tarea.result()
                    raise RuntimeError("La voz inglesa o el micrófono se detuvieron.")
        finally:
            self.lector = None
            for tarea in tareas:
                tarea.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)


async def _desviar(desvio: Desvio) -> None:
    while True:
        try:
            await desvio.revisar()
        except (RuntimeError, ValueError):
            pass  # Un flujo que se cierra a la vez: se repite enseguida.
        await asyncio.sleep(1.5)


async def _calibrar(microfono: str) -> int:
    bloques: list[bytes] = []
    captura = capturar(microfono=microfono)
    try:
        async for bloque in captura:
            bloques.append(bloque)
            if len(bloques) == BLOQUES_CALIBRADO + 3:
                break
    finally:
        await captura.aclose()
    return umbral_de_ruido(bloques[3:])  # Los primeros pueden traer un chasquido.


class Llamada:
    """Los dos sentidos a la vez. Se maneja igual que un `Motor`.

    Los avisos llevan delante quién habla: `OTRO` o `YO`.
    """

    def __init__(
        self,
        config: Config,
        al_subtitular: Callable[[str, Subtitulo], None],
        al_cambiar: Callable[[str, str, str], None],
        salida: str | None = None,
        microfono: str | None = None,
    ):
        self.config, self.salida, self.microfono = config, salida, microfono
        self.al_cambiar = al_cambiar
        self.al_hablar: Callable[[str, Bloque], None] = lambda quien, bloque: None
        self.lector_otro: Lector | None = None  # Se conserva al terminar, para el resumen.
        self.umbral = 0
        self._bucle: asyncio.AbstractEventLoop | None = None
        self._parar: asyncio.Event | None = None
        self.otro = Motor(replace(config), lambda s: al_subtitular(OTRO, s),
                          lambda e, d: self._estado(OTRO, e, d), salida)
        self.yo = MotorMicrofono(
            replace(config, voz=config.voz_inglesa, volumen_voz=100, velocidad_voz=100),
            lambda s: al_subtitular(YO, s), lambda e, d: self._estado(YO, e, d), "")
        self.otro.al_hablar = lambda bloque: self.al_hablar(OTRO, bloque)
        self.yo.al_hablar = lambda bloque: self.al_hablar(YO, bloque)

    def _estado(self, quien: str, estado: str, detalle: str) -> None:
        if quien == OTRO and estado == "aviso":
            self.config.con_voz = self.otro.config.con_voz  # La voz se desactivó por un fallo.
        self.al_cambiar(quien, estado, detalle)

    def segundos_en_curso(self) -> float:
        return self.otro.segundos_en_curso() + self.yo.segundos_en_curso()

    # Estos métodos se pueden llamar desde otro hilo.
    def silenciar(self, silenciado: bool) -> None:
        self.yo.silenciado = silenciado

    def detener(self) -> None:
        if self._bucle and not self._bucle.is_closed():
            self._bucle.call_soon_threadsafe(self._parar.set)

    def aplicar_config(self) -> None:
        for nombre in EN_VIVO:
            setattr(self.otro.config, nombre, getattr(self.config, nombre))
        self.yo.config.pausa = self.config.pausa
        self.otro.aplicar_config()

    async def ejecutar(self) -> None:
        self._bucle, self._parar = asyncio.get_running_loop(), asyncio.Event()
        virtual, fin = MicrofonoVirtual(), asyncio.create_task(self._parar.wait())
        try:
            preparado = asyncio.create_task(self._preparar(virtual))
            await asyncio.wait({preparado, fin}, return_when=asyncio.FIRST_COMPLETED)
            if not preparado.done():
                preparado.cancel()
                await asyncio.gather(preparado, return_exceptions=True)
                return
            preparado.result()
            await self._conversar(virtual, fin)
        finally:
            fin.cancel()
            await virtual.cerrar()

    async def _preparar(self, virtual: MicrofonoVirtual) -> None:
        microfono = self.microfono or await microfono_predeterminado()
        if microfono == MICROFONO:
            raise RuntimeError("El micrófono predeterminado es el del traductor. "
                               "Elige el tuyo en los ajustes de sonido.")
        self.yo.microfono = microfono
        await virtual.abrir()
        self.al_cambiar(YO, "preparando", "Preparando la voz inglesa (la primera vez se descarga)")
        await asyncio.to_thread(
            preparar, VOCES_INGLESAS[self.config.voz_inglesa][0], CARPETA_VOCES)
        self.al_cambiar(YO, "preparando", "Midiendo el ruido: no hables durante 2 segundos")
        self.umbral = self.yo.umbral = await _calibrar(microfono)
        self.al_cambiar(YO, "listo", "Listo, ya puedes hablar")

    async def _conversar(self, virtual: MicrofonoVirtual, fin: asyncio.Task) -> None:
        motores = (self.otro, self.yo)
        tareas = [asyncio.create_task(m.ejecutar()) for m in motores]
        desvio = Desvio()
        vigia = asyncio.create_task(_desviar(desvio))
        try:
            while not any(t.done() for t in (*tareas, fin)):
                await asyncio.wait({*tareas, fin}, timeout=1, return_when=asyncio.FIRST_COMPLETED)
                self.lector_otro = self.otro.lector or self.lector_otro
                if not virtual.vivo:
                    raise RuntimeError("El micrófono virtual se cerró.")
        finally:
            vigia.cancel()
            await asyncio.gather(vigia, return_exceptions=True)
            await desvio.deshacer()
            for motor in motores:
                motor.detener()
            resultados = await asyncio.gather(*tareas, return_exceptions=True)
        for resultado in resultados:
            if isinstance(resultado, BaseException):
                raise resultado


# --- Terminal ----------------------------------------------------------------
def aviso(texto: str) -> None:
    print(f"· {texto}", file=sys.stderr, flush=True)


def _mostrar(quien: str, sub: Subtitulo) -> None:
    if sub.terminado:
        print(f"{quien.upper():4}: {sub.firme}", flush=True)
        if sub.original and sub.original != sub.firme:
            print(f"      ({sub.original})", flush=True)


def _resumen(nombre: str, motor: Motor, lector: Lector | None) -> float:
    segundos = sum(s.segundos for s in motor.sesiones if s.conectada)
    retrasos = [r for s in motor.sesiones for r in s.retrasos]
    texto = f"{nombre}: conectado {segundos / 60:.1f} min"
    if retrasos:
        texto += (f"; traducción completa a los {statistics.median(retrasos):.1f} s de acabar la "
                  f"frase (máximo {max(retrasos):.1f} s)")
    if lector and lector.esperas:
        texto += f"; la voz esperó {statistics.median(lector.esperas):.1f} s más"
        if lector.saltadas:
            texto += f" y saltó {lector.saltadas} fragmentos"
    aviso(texto + ".")
    return segundos


def ejecutar(config: Config, microfono: str | None, salida: str | None,
             guardar: bool = False) -> None:
    config.con_voz = True
    llamada = Llamada(config, _mostrar, lambda quien, _e, detalle: aviso(f"{quien}: {detalle}"),
                      salida, microfono)
    conversacion = Conversacion(llamada=True, al_fallar=aviso)
    if guardar:
        llamada.al_hablar = conversacion.anotar

    def tecla(bucle: asyncio.AbstractEventLoop) -> None:
        if not sys.stdin.readline():
            bucle.remove_reader(sys.stdin)
            return
        llamada.silenciar(not llamada.yo.silenciado)
        aviso("Micrófono SILENCIADO" if llamada.yo.silenciado else "Micrófono activo")

    def salir() -> None:
        # Funciona aunque se bloquee una biblioteca, y muestra dónde. Los procesos de audio
        # terminan con el nuestro.
        faulthandler.dump_traceback_later(SEGUNDOS_CIERRE, exit=True)
        aviso("Cerrando...")
        llamada.detener()

    async def principal() -> None:
        bucle = asyncio.get_running_loop()
        for senal in (signal.SIGINT, signal.SIGTERM):
            bucle.add_signal_handler(senal, salir)
        if sys.stdin.isatty():
            bucle.add_reader(sys.stdin, tecla, bucle)
        try:
            await llamada.ejecutar()
        finally:
            if sys.stdin.isatty():
                bucle.remove_reader(sys.stdin)

    aviso("Modo llamada, experimental. Usa auriculares. Se envían a Soniox tu voz y la de los "
          "demás: avísales y pide permiso.")
    if guardar:
        aviso("Guardando la conversación en un archivo: díselo también a los demás.")
    aviso("No hace falta cambiar nada en Meet, Zoom... Las aplicaciones reciben tu voz traducida y, "
          "al salir, vuelven a tu micrófono normal.")
    aviso("Intro silencia o activa tu micrófono. Ctrl+C para salir.")
    try:
        asyncio.run(principal())
    except Exception as error:
        sys.exit(f"Error: {error}")
    finally:
        conversacion.cerrar()
        total = _resumen(OTRO, llamada.otro, llamada.lector_otro)
        total += _resumen(YO, llamada.yo, llamada.yo.voz)
        aviso(f"Coste aproximado: {coste(total):.4f} $.")
        if conversacion.ruta:
            aviso(f"Conversación guardada en {conversacion.ruta}")
