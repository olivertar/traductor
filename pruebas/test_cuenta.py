"""Claves y consultas a Soniox, sin red ni gasto."""

import io
import json
import stat
import tempfile
import unittest
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from traductor import config, cuenta


def responder(datos):
    return mock.patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(datos).encode()))


class PruebasClaves(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "sub/claves.json"
        for nombre, valor in (("RUTA_CLAVES", self.ruta), ("RAIZ", Path(carpeta.name))):
            parche = mock.patch.object(config, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)

    def test_guarda_en_privado_y_borra(self):
        with self.assertRaises(config.FaltaClave):
            config.leer_clave()
        config.guardar_clave("proyecto", "abc")
        config.guardar_clave("organizacion", "org")
        self.assertEqual(stat.S_IMODE(self.ruta.stat().st_mode), 0o600)
        config.guardar_clave("organizacion", "")
        self.assertEqual((config.leer_clave(), config.leer_clave_organizacion()), ("abc", ""))

    def test_env_solo_si_no_hay_clave_guardada(self):
        (config.RAIZ / ".env").write_text("SONIOX_API_KEY=del-env\n")
        self.assertEqual(config.leer_clave(), "del-env")
        config.guardar_clave("proyecto", "guardada")
        self.assertEqual(config.leer_clave(), "guardada")


class PruebasCuenta(unittest.TestCase):
    def test_gasto(self):
        hoy = datetime.now(UTC).date().isoformat()
        with responder({"total": {"days": ["2000-01-01", hoy], "cost_usd": ["1.0", "0.25"],
                                  "total_cost_usd": "1.25"}}):
            self.assertEqual(cuenta.consultar_gasto("x"), cuenta.Gasto(0.25, 1.25))

    def test_saldo(self):
        with responder({"available_balance_usd": "9.5", "balance_exhausted": False,
                        "autopay_enabled": True}):
            self.assertEqual(cuenta.consultar_saldo("x"), cuenta.Saldo(9.5, False, True))

    def test_minutos_restantes(self):
        self.assertAlmostEqual(config.minutos_restantes(config.PRECIO_HORA, 0), 60)
        self.assertAlmostEqual(config.minutos_restantes(config.PRECIO_HORA, 1800), 30)
        self.assertEqual(config.minutos_restantes(0.01, 9999), 0)

    def test_errores_legibles(self):
        casos = ((urllib.error.HTTPError("u", 401, "", None, None), "no reconoce"),
                 (urllib.error.HTTPError("u", 403, "", None, None), "permiso"),
                 (urllib.error.URLError("sin red"), "conectar"))
        for fallo, texto in casos:
            with (self.subTest(texto), mock.patch("urllib.request.urlopen", side_effect=fallo),
                  self.assertRaisesRegex(cuenta.ErrorCuenta, texto)):
                cuenta.comprobar_clave("x")
        with self.assertRaises(cuenta.ErrorCuenta):
            cuenta.comprobar_clave("clavé")


if __name__ == "__main__":
    unittest.main()
