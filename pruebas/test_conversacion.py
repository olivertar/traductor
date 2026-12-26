"""Conversación guardada: agrupado de textos y archivo, sin gasto ni red."""

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from traductor import conversacion  # noqa: E402
from traductor.config import Config  # noqa: E402
from traductor.conversacion import Conversacion  # noqa: E402
from traductor.soniox import LETRAS_BLOQUE, Agrupador, Bloque, Sesion  # noqa: E402
from traductor.ventana import Ventana  # noqa: E402

HORA = datetime(2026, 12, 26, 16, 30, 12)


def token(texto, estado="none", firme=True, **otros):
    return {"text": texto, "is_final": firme, "translation_status": estado, **otros}


def bloque(original="Hello.", traduccion="Hola.", traducido=True):
    return Bloque(HORA, original, traduccion, traducido, "es", "en")


class PruebasAgrupador(unittest.TestCase):
    def setUp(self):
        self.bloques = []
        self.agrupador = Agrupador("es", self.bloques.append, lambda ms: HORA)

    def anotar(self, *tokens):
        for t in tokens:
            self.agrupador.anotar(t)

    def test_un_numero_distinto_de_frases_no_descoloca_el_original(self):
        self.anotar(token("Well, yes. I agree.", "original", language="en"),
                    token("Pues sí, estoy de acuerdo.", "translation"), token("<end>"),
                    token("Bye.", "original"), token("Adiós.", "translation"), token("<end>"))
        self.assertEqual([(b.original, b.traduccion) for b in self.bloques],
                         [("Well, yes. I agree.", "Pues sí, estoy de acuerdo."), ("Bye.", "Adiós.")])
        self.assertEqual(self.bloques[0].idioma_original, "en")

    def test_ignora_lo_provisional(self):
        self.anotar(token("Hel", "original", False), token("Hello.", "original"),
                    token("Hola.", "translation"), token("<end>"))
        self.assertEqual(self.bloques[0].original, "Hello.")

    def test_espera_la_traduccion_que_llega_tras_la_pausa(self):
        self.anotar(token("Hello.", "original"), token("<end>"), token("Hola.", "translation"))
        self.agrupador.cerrar()
        self.assertEqual([(b.original, b.traduccion) for b in self.bloques], [("Hello.", "Hola.")])

    def test_corta_un_monologo_solo_con_las_frases_igualadas(self):
        largo = "a" * LETRAS_BLOQUE
        self.anotar(token(f"{largo}. More.", "original"), token(f"{largo}.", "translation"))
        self.agrupador.cortar_si_es_largo()
        self.assertEqual(self.bloques, [])
        self.anotar(token(" Más.", "translation"))
        self.agrupador.cortar_si_es_largo()
        self.assertEqual(len(self.bloques), 1)


class PruebasSesion(unittest.IsolatedAsyncioTestCase):
    async def test_un_corte_no_pierde_lo_ya_oido(self):
        async def ws():
            yield json.dumps({"tokens": [token("Hello", "original"), token("Hola", "translation")]})

        bloques = []
        sesion = Sesion("x", lambda s: None, al_hablar=bloques.append)
        with self.assertRaises(ConnectionError):
            await sesion._recibir(ws())
        self.assertEqual([b.traduccion for b in bloques], ["Hola"])


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name) / "Traductor"


class PruebasArchivo(ConCarpeta):
    def test_formato_y_permisos(self):
        c = Conversacion(llamada=True, carpeta=self.carpeta)
        c.anotar("Otro", bloque())
        c.anotar("Yo", bloque("Vale.", "Vale.", False))
        antes = c.ruta.read_text()  # Ya está en disco sin cerrar.
        self.assertIn("[16:30:12] Otro  \nEN: Hello.  \nES: Hola.\n\n[16:30:12] Yo  \nES: Vale.\n", antes)
        c.cerrar()
        c.anotar("Yo", bloque())  # Tras cerrar no se escribe nada más.
        self.assertTrue(c.ruta.read_text().startswith(antes + "---\nFin: "))
        self.assertEqual(c.ruta.read_text().count("Fin: "), 1)
        self.assertEqual(c.ruta.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.carpeta.stat().st_mode & 0o777, 0o700)

    def test_sin_frases_no_hay_archivo(self):
        Conversacion(carpeta=self.carpeta).cerrar()
        self.assertFalse(self.carpeta.exists())

    def test_no_pisa_otra_conversacion(self):
        rutas = set()
        for _ in range(2):
            c = Conversacion(carpeta=self.carpeta)
            c.anotar("Audio", bloque())
            rutas.add(c.ruta)
        self.assertEqual(len(rutas), 2)

    def test_un_fallo_de_disco_avisa_una_vez_y_no_interrumpe(self):
        self.carpeta.write_text("no es una carpeta")
        avisos = []
        c = Conversacion(carpeta=self.carpeta, al_fallar=avisos.append)
        c.anotar("Audio", bloque())
        c.anotar("Audio", bloque())
        self.assertEqual(len(avisos), 1)


class PruebasVentana(ConCarpeta):
    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        parche = mock.patch.object(conversacion, "carpeta_conversaciones", lambda: self.carpeta)
        parche.start()
        self.addCleanup(parche.stop)
        self.ventana = Ventana(Config(), None)
        self.ventana.guardado.stop()
        self.addCleanup(self.ventana.guardado.stop)

    def test_solo_guarda_con_el_boton_activado(self):
        v = self.ventana
        self.assertFalse(v.boton_guardar.isChecked())
        v._anotar("Audio", bloque())
        self.assertFalse(self.carpeta.exists())
        v.hilo = mock.Mock()  # Como si estuviera traduciendo.
        v.boton_guardar.click()
        v._anotar("Audio", bloque())
        v.boton_guardar.click()
        v._anotar("Audio", bloque("Secret.", "Secreto."))
        (ruta,) = self.carpeta.iterdir()
        self.assertIn("Hola.", ruta.read_text())
        self.assertNotIn("Secreto", ruta.read_text())
        v.hilo = None


if __name__ == "__main__":
    unittest.main()
