"""Modo llamada (experimental): traduce en los dos sentidos a la vez.

El otro habla en inglés -> voz en español en tus auriculares (el motor de siempre).
Tú hablas en español -> voz en inglés en un micrófono virtual que se elige en la llamada.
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
from .soniox import Subtitulo
from .voces import preparar
from .voz import Lector

BLOQUES_CALIBRADO = 20
SEGUNDOS_CIERRE = 15  # Si el cierre tarda más, se fuerza.
UMBRAL_MINIMO, UMBRAL_MAXIMO = 300, 3000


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


def aviso(texto: str) -> None:
    print(f"· {texto}", file=sys.stderr, flush=True)


def _mostrar(quien: str) -> Callable[[Subtitulo], None]:
    def mostrar(sub: Subtitulo) -> None:
        if sub.terminado:
            print(f"{quien}: {sub.firme}", flush=True)
            if sub.original and sub.original != sub.firme:
                print(f"      ({sub.original})", flush=True)
    return mostrar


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


async def _llamada(config: Config, voz_inglesa: str, microfono: str | None,
                   salida: str | None, conversacion: Conversacion | None) -> None:
    microfono = microfono or await microfono_predeterminado()
    if microfono == MICROFONO:
        raise RuntimeError("El micrófono predeterminado es el del traductor. "
                           "Elige el tuyo en los ajustes de sonido.")
    virtual = MicrofonoVirtual()
    await virtual.abrir()
    motores: list[Motor] = []
    bucle = asyncio.get_running_loop()
    lector_entrada: Lector | None = None
    try:
        aviso(f"Micrófono: {microfono}")
        aviso("Preparando la voz inglesa (la primera vez se descarga, unos 60 MB).")
        await asyncio.to_thread(preparar, VOCES_INGLESAS[voz_inglesa][0], CARPETA_VOCES)
        aviso("Midiendo el ruido de fondo: no hables durante 2 segundos.")
        umbral = await _calibrar(microfono)

        entrada = Motor(replace(config, con_voz=True), _mostrar("OTRO"),
                        lambda _e, detalle: aviso(f"Otro: {detalle}"), salida)
        yo = MotorMicrofono(replace(config, voz=voz_inglesa, volumen_voz=100, velocidad_voz=100),
                            _mostrar("YO  "), lambda _e, detalle: aviso(f"Yo: {detalle}"), microfono)
        yo.umbral = umbral
        if conversacion:
            entrada.al_hablar = lambda bloque: conversacion.anotar("Otro", bloque)
            yo.al_hablar = lambda bloque: conversacion.anotar("Yo", bloque)
        motores = [entrada, yo]

        def tecla() -> None:
            linea = sys.stdin.readline()
            if not linea:
                bucle.remove_reader(sys.stdin)
                return
            yo.silenciado = not yo.silenciado
            aviso("Micrófono SILENCIADO" if yo.silenciado else "Micrófono activo")

        parada = asyncio.Event()
        for senal in (signal.SIGINT, signal.SIGTERM):
            bucle.add_signal_handler(senal, parada.set)
        if sys.stdin.isatty():
            bucle.add_reader(sys.stdin, tecla)
        aviso(f"Listo (umbral {umbral}). La llamada pasa sola por el traductor: no hace falta "
              "cambiar nada en Meet, Zoom...")
        aviso("Las aplicaciones reciben tu voz traducida. Al salir, vuelven a tu micrófono normal.")
        aviso("Intro silencia o activa tu micrófono. Ctrl+C para salir.")

        tareas = [asyncio.create_task(m.ejecutar()) for m in motores]
        fin = asyncio.create_task(parada.wait())
        desvio = Desvio()
        vigia = asyncio.create_task(_desviar(desvio))
        try:
            while not any(t.done() for t in (*tareas, fin)):
                await asyncio.wait({*tareas, fin}, timeout=1, return_when=asyncio.FIRST_COMPLETED)
                lector_entrada = entrada.lector or lector_entrada
                if not virtual.vivo:
                    raise RuntimeError("El micrófono virtual se cerró.")
        finally:
            fin.cancel()
            # Funciona aunque se bloquee una biblioteca, y muestra dónde. Los procesos de audio
            # terminan con el nuestro.
            faulthandler.dump_traceback_later(SEGUNDOS_CIERRE, exit=True)
            aviso("Cerrando...")
            for motor in motores:
                motor.detener()
            vigia.cancel()
            await asyncio.gather(vigia, return_exceptions=True)
            await desvio.deshacer()
            resultados = await asyncio.gather(*tareas, return_exceptions=True)
            if conversacion:
                conversacion.cerrar()
        for resultado in resultados:
            if isinstance(resultado, BaseException):
                raise resultado
    finally:
        if sys.stdin.isatty():
            bucle.remove_reader(sys.stdin)
        await virtual.cerrar()
        if motores:
            total = _resumen("Otro", motores[0], lector_entrada)
            total += _resumen("Yo", motores[1], motores[1].voz)
            aviso(f"Coste aproximado: {coste(total):.4f} $.")


def ejecutar(config: Config, voz_inglesa: str, microfono: str | None, salida: str | None,
             guardar: bool = False) -> None:
    conversacion = Conversacion(llamada=True, al_fallar=aviso) if guardar else None
    aviso("Modo llamada, experimental. Usa auriculares. Se envían a Soniox tu voz y la de los "
          "demás: avísales y pide permiso.")
    if guardar:
        aviso("Guardando la conversación en un archivo: díselo también a los demás.")
    try:
        asyncio.run(_llamada(config, voz_inglesa, microfono, salida, conversacion))
    except KeyboardInterrupt:
        pass
    except Exception as error:
        sys.exit(f"Error: {error}")
    finally:
        if conversacion:
            conversacion.cerrar()
            if conversacion.ruta:
                aviso(f"Conversación guardada en {conversacion.ruta}")
