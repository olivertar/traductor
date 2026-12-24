"""Nada debe arrancar sin aceptar los términos."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QPushButton

from traductor import __main__ as principal
from traductor import config, terminal, ventana


class PruebasTerminos(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for parche in (mock.patch.object(config, "RUTA_CONFIG", Path(carpeta.name) / "c.json"),
                       mock.patch.object(ventana, "_preparar_qt")):
            parche.start()
            self.addCleanup(parche.stop)

    def test_terminal_exige_aceptar(self):
        with (mock.patch.object(terminal, "ejecutar") as ejecutar,
              mock.patch("sys.argv", ["traductor", "--terminal"])):
            with self.assertRaises(SystemExit):
                principal.main()
            ejecutar.assert_not_called()
            config.Config.cargar().aceptar_terminos()
            principal.main()
            ejecutar.assert_called_once()

    def test_unos_terminos_nuevos_se_vuelven_a_pedir(self):
        config.Config().aceptar_terminos()
        self.assertTrue(config.Config.cargar().terminos_al_dia)
        with mock.patch.object(config, "VERSION_TERMINOS", 99):
            self.assertFalse(config.Config.cargar().terminos_al_dia)

    def test_ventana(self):
        app = QApplication.instance() or QApplication([])
        dialogo = ventana.Terminos()
        aceptar = next(b for b in dialogo.findChildren(QPushButton) if "Aceptar" in b.text())
        self.assertFalse(aceptar.isEnabled())
        dialogo.findChild(QCheckBox).setChecked(True)
        self.assertTrue(aceptar.isEnabled())
        with (mock.patch.object(ventana, "QApplication", return_value=app),
              mock.patch.object(ventana, "QLockFile"),
              mock.patch.object(ventana, "Ventana") as creada,
              mock.patch.object(ventana.Terminos, "exec", return_value=QDialog.Rejected)):
            self.assertEqual(ventana.ejecutar(config.Config(), None), 0)
            creada.assert_not_called()
        self.assertFalse(config.Config.cargar().terminos_al_dia)


if __name__ == "__main__":
    unittest.main()
