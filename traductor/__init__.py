__version__ = "0.1.1"

import os

# ONNX Runtime, que ejecuta las voces, envía por defecto datos del equipo a Microsoft.
# Solo se puede evitar del todo antes de cargarlo, y este archivo se ejecuta siempre primero.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
