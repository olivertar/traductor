"""Modo llamada sin gasto: servidor de Soniox, micrófono, voz y ventana simulados."""

import array
import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from websockets.asyncio.server import serve

from pruebas.test_motor import RUIDO, SILENCIO, tokens
from traductor import config, enrutado, llamada, motor, soniox, ventana
from traductor.captura import BYTES_BLOQUE


class LectorFalso:
    dicho: list[str] = []

    def __init__(self, _config, destino, retraso_maximo):
        self.destino, self.retraso_maximo, self.esperas, self.saltadas = destino, retraso_maximo, [], 0

    def decir(self, texto):
        self.dicho.append(texto.strip())

    async def ejecutar(self):
        await asyncio.Event().wait()


async def microfono_falso(salida=None, microfono=None):
    assert microfono == "mi-micro" and salida is None
    while True:
        await asyncio.sleep(0.005)
        yield RUIDO


class PruebasLlamada(unittest.IsolatedAsyncioTestCase):
    async def correr(self, respuesta, silenciado=False):
        LectorFalso.dicho = []
        self.peticiones, self.audio = [], []

        async def atender(ws):
            self.peticiones.append(json.loads(await ws.recv()))
            await ws.send(respuesta)
            async for bloque in ws:
                if not bloque:
                    break
                self.audio.append(bloque)
            await ws.send('{"tokens": [], "finished": true}')

        with tempfile.TemporaryDirectory() as datos:
            async with serve(atender, "127.0.0.1", 0) as servidor:
                puerto = servidor.sockets[0].getsockname()[1]
                with (mock.patch.object(soniox, "URL", f"ws://127.0.0.1:{puerto}"),
                      mock.patch.object(motor, "leer_clave", lambda: "x"),
                      mock.patch.object(llamada, "capturar", microfono_falso),
                      mock.patch.object(llamada, "Lector", LectorFalso),
                      mock.patch.object(config, "RUTA_CONSUMO", config.Path(datos) / "c.csv")):
                    m = llamada.MotorMicrofono(
                        config.Config(), lambda s: None, lambda e, d: None, "mi-micro")
                    m.silenciado = silenciado
                    tarea = asyncio.create_task(m.ejecutar())
                    await asyncio.wait({tarea}, timeout=1)
                    m.detener()
                    await asyncio.wait_for(tarea, 6)
        return m

    async def test_traduce_al_ingles_y_lo_lee_en_el_microfono_virtual(self):
        m = await self.correr(tokens("Good", " morning."))
        self.assertEqual(self.peticiones[0]["translation"]["target_language"], "en")
        self.assertEqual(LectorFalso.dicho, ["Good morning."])
        self.assertEqual(m.voz.destino, llamada.LLAMADA)
        self.assertEqual(m.voz.retraso_maximo, float("inf"))

    async def test_lo_dicho_en_ingles_tambien_se_lee(self):
        await self.correr(tokens("Okay", " thanks.", estado="none"))
        self.assertEqual(LectorFalso.dicho, ["Okay thanks."])

    async def test_silenciado_no_conecta_ni_envia(self):
        await self.correr(tokens("Nada."), silenciado=True)
        self.assertEqual(self.peticiones, [])
        self.assertEqual(self.audio, [])


class PruebasUmbral(unittest.TestCase):
    def test_se_adapta_al_ruido_con_limites(self):
        ruido = array.array("h", [200] * (BYTES_BLOQUE // 2)).tobytes()
        self.assertEqual(llamada.umbral_de_ruido([SILENCIO] * 5), llamada.UMBRAL_MINIMO)
        self.assertEqual(llamada.umbral_de_ruido([ruido] * 5 + [RUIDO]), 600)
        self.assertEqual(llamada.umbral_de_ruido([RUIDO] * 5), llamada.UMBRAL_MAXIMO)


class PruebasDesvio(unittest.TestCase):
    def test_mueve_solo_flujos_de_otras_aplicaciones(self):
        def nodo(numero, clase, nombre, **otros):
            return {"id": numero, "info": {"props": {
                "media.class": clase, "node.name": nombre, "object.serial": numero + 100, **otros}}}

        objetos = [
            {"id": 1}, {"id": 2, "info": None},
            nodo(10, "Audio/Sink", enrutado.ENTRADA), nodo(11, "Audio/Source", enrutado.MICROFONO),
            nodo(20, "Stream/Output/Audio", "Google Chrome"),
            nodo(21, "Stream/Input/Audio", "Google Chrome input"),
            nodo(22, "Stream/Output/Audio", "traductor-voz"),
            nodo(23, "Stream/Input/Audio", "traductor-microfono-captura"),
            nodo(24, "Stream/Input/Audio", "grabador", **{"stream.capture.sink": True}),
        ]
        self.assertEqual(enrutado.por_desviar(objetos), {20: 110, 21: 111})
        # Sin salida virtual (voz desactivada) el sonido no se toca.
        self.assertEqual(enrutado.por_desviar(objetos[:2] + objetos[3:]), {21: 111})



class PruebasDesvioRepetido(unittest.IsolatedAsyncioTestCase):
    async def test_solo_repite_si_cambia_el_dispositivo(self):
        ordenes = []

        async def ejecutar(*orden):
            ordenes.append(orden)
            return "[]"

        with (mock.patch.object(enrutado, "_ejecutar", ejecutar),
              mock.patch.object(enrutado, "por_desviar", side_effect=[{20: 1}, {20: 1}, {20: 2}])):
            desvio = enrutado.Desvio()
            for _ in range(3):
                await desvio.revisar()
            await desvio.deshacer()
        self.assertEqual([o[1:4] for o in ordenes if o[0] == "pw-metadata"],
                         [("20", "target.object", "1"), ("20", "target.object", "2"),
                          ("-d", "20", "target.object")])


class PruebasVentana(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        for nombre in ("Motor", "Llamada"):
            # Clases vacías: isinstance debe seguir funcionando y no se captura nada.
            falsa = type(nombre, (), {"__init__": lambda s, *a: setattr(s, "silencios", []),
                                      "silenciar": lambda s, v: s.silencios.append(v),
                                      "detener": lambda s: None})
            parche = mock.patch.object(ventana, nombre, falsa)
            parche.start()
            self.addCleanup(parche.stop)
        parche = mock.patch.object(ventana.threading, "Thread")
        parche.start()
        self.addCleanup(parche.stop)
        self.v = ventana.Ventana(config.Config(), None)
        self.addCleanup(self.v.guardado.stop)

    def test_el_microfono_solo_se_usa_si_se_pide(self):
        self.v.iniciar()
        self.assertIsInstance(self.v.motor, ventana.Motor)
        self.v.boton_llamada.click()  # Para lo actual y vuelve a empezar como llamada.
        self.assertTrue(self.v.reinicio)
        self.v._fin(None)
        self.assertIsInstance(self.v.motor, ventana.Llamada)
        self.assertTrue(self.v.config.con_voz)
        self.v.boton_llamada.click()
        self.v._fin(None)
        self.assertIsInstance(self.v.motor, ventana.Motor)

    def test_silenciar_no_se_arrastra_a_la_siguiente_llamada(self):
        self.v.boton_llamada.click()
        self.v._estado(llamada.YO, "listo", "")
        self.assertFalse(self.v.boton_micro.isHidden())
        self.v.boton_micro.click()
        self.assertEqual(self.v.motor.silencios, [True])
        self.v._fin(None)
        self.assertTrue(self.v.boton_micro.isHidden())
        self.v.iniciar()
        self.assertFalse(self.v.boton_micro.isChecked())

    def test_verde_si_se_envia_en_cualquier_sentido(self):
        self.v.boton_llamada.click()
        self.v._estado(llamada.YO, "traduciendo", "Traduciendo")
        self.v._estado(llamada.OTRO, "pausa", "En pausa")
        self.assertEqual(self.v.detalle.text(), "Traduciendo")
        self.v._estado(llamada.YO, "pausa", "En pausa")
        self.assertEqual(self.v.detalle.text(), "En pausa")

    def test_lo_mio_no_tapa_el_subtitulo_del_otro(self):
        self.v.boton_llamada.click()
        self.v._subtitulo(llamada.OTRO, soniox.Subtitulo("Hola.", terminado=True))
        self.v._subtitulo(llamada.YO, soniox.Subtitulo("Good morning.", terminado=True))
        self.assertEqual(self.v.texto.anterior, "Hola.")
        self.assertEqual(self.v.dicho.text(), "Tú: Good morning.")


if __name__ == "__main__":
    unittest.main()
