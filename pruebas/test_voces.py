"""Solo se usan voces con la huella esperada."""

import hashlib
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from traductor import voces
from traductor.config import VOCES, VOCES_INGLESAS

MODELO = "es_ES-prueba-medium"
BUENO = b"contenido bueno"


class PruebasVoces(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name)
        huella = hashlib.sha256(BUENO).hexdigest()
        parche = mock.patch.dict(voces.HUELLAS, {MODELO: (huella, huella)})
        parche.start()
        self.addCleanup(parche.stop)

    def _red(self, contenido):
        return mock.patch.object(voces.urllib.request, "urlopen",
                                 side_effect=lambda *_a, **_k: BytesIO(contenido))

    def test_todas_las_voces_tienen_huella(self):
        self.assertEqual({modelo for modelo, _ in (VOCES | VOCES_INGLESAS).values()},
                         set(voces.HUELLAS) - {MODELO})

    def test_descarga_y_no_repite(self):
        with self._red(BUENO) as red:
            ruta = voces.preparar(MODELO, self.carpeta)
            voces.preparar(MODELO, self.carpeta)
        self.assertEqual(ruta.read_bytes(), BUENO)
        self.assertEqual(red.call_count, 2)  # Modelo y configuración, una sola vez.
        self.assertIn(voces.REVISION, red.call_args.args[0])

    def test_descarta_lo_que_no_coincide(self):
        with self._red(b"manipulado"), self.assertRaises(RuntimeError):
            voces.preparar(MODELO, self.carpeta)
        self.assertEqual(list(self.carpeta.iterdir()), [])

    def test_sustituye_un_archivo_alterado(self):
        (self.carpeta / f"{MODELO}.onnx").write_bytes(b"alterado")
        with self._red(BUENO):
            ruta = voces.preparar(MODELO, self.carpeta)
        self.assertEqual(ruta.read_bytes(), BUENO)

    def test_sin_red_da_un_error_claro(self):
        with (mock.patch.object(voces.urllib.request, "urlopen", side_effect=OSError("sin red")),
              self.assertRaisesRegex(RuntimeError, "no se pudo descargar")):
            voces.preparar(MODELO, self.carpeta)
