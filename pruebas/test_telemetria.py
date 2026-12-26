"""Las voces no deben crear ni enviar la telemetría de ONNX Runtime."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CARGAR = "import traductor, onnxruntime; onnxruntime.get_available_providers()"


class PruebasTelemetria(unittest.TestCase):
    def test_no_deja_rastro(self):
        with tempfile.TemporaryDirectory() as casa:
            entorno = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
            entorno |= {"HOME": casa, "XDG_CACHE_HOME": f"{casa}/.cache"}
            subprocess.run([sys.executable, "-c", CARGAR], env=entorno, check=True, timeout=30)
            self.assertEqual(list(Path(casa).rglob("*onnxruntime*")), [])


if __name__ == "__main__":
    unittest.main()
