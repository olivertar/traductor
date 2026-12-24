"""Preferencias, clave y registro de consumo."""

import csv
import json
import os
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_VOCES = RAIZ / "voces"
RUTA_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "traductor/config.json"
RUTA_CONSUMO = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "traductor/consumo.csv"
PRECIO_HORA = 0.18  # Dólares, estimación publicada por Soniox.

# Nombre visible -> (modelo de Piper, número de hablante)
VOCES = {
    "España, hombre": ("es_ES-davefx-medium", None),
    "España, hombre 2": ("es_ES-sharvard-medium", 0),
    "España, mujer": ("es_ES-sharvard-medium", 1),
    "México, hombre": ("es_MX-ald-medium", None),
    "México, mujer": ("es_MX-claude-high", None),
    "Argentina, mujer": ("es_AR-daniela-high", None),
}


class FaltaClave(Exception):
    pass


@dataclass
class Config:
    con_original: bool = False
    con_voz: bool = False
    voz: str = "España, hombre"
    velocidad_voz: int = 100
    acelerar_voz: bool = True
    volumen_original: int = 40
    volumen_voz: int = 100
    tamano_letra: int = 22
    lineas: int = 2
    opacidad: int = 75
    pausa: int = 30
    geometria: list[int] | None = None

    @classmethod
    def cargar(cls) -> "Config":
        try:
            datos = json.loads(RUTA_CONFIG.read_text())
            conocidos = {c.name for c in fields(cls)}
            config = cls(**{k: v for k, v in datos.items() if k in conocidos})
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()
        if config.voz not in VOCES:
            config.voz = cls.voz
        return config

    def guardar(self) -> None:
        RUTA_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        temporal = RUTA_CONFIG.with_suffix(".tmp")
        temporal.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2))
        temporal.replace(RUTA_CONFIG)


def leer_clave() -> str:
    archivo = RAIZ / ".env"
    if archivo.exists():
        for linea in archivo.read_text().splitlines():
            nombre, _, valor = linea.partition("=")
            if nombre.strip() == "SONIOX_API_KEY" and valor.strip():
                return valor.strip().strip("\"'")
    raise FaltaClave(f"Falta SONIOX_API_KEY en {archivo}")


def coste(segundos: float) -> float:
    return segundos / 3600 * PRECIO_HORA


def anotar_consumo(segundos: float) -> None:
    RUTA_CONSUMO.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not RUTA_CONSUMO.exists()
    with RUTA_CONSUMO.open("a", newline="") as archivo:
        tabla = csv.writer(archivo)
        if nuevo:
            tabla.writerow(["fin", "segundos", "coste_usd"])
        tabla.writerow([datetime.now().isoformat(timespec="seconds"),
                        f"{segundos:.1f}", f"{coste(segundos):.5f}"])


def consumo() -> dict[str, float]:
    """Segundos conectados hoy, este mes y en total."""
    totales = {"hoy": 0.0, "mes": 0.0, "total": 0.0}
    hoy = datetime.now().date().isoformat()
    if RUTA_CONSUMO.exists():
        with RUTA_CONSUMO.open(newline="") as archivo:
            for fila in csv.DictReader(archivo):
                segundos = float(fila["segundos"])
                totales["total"] += segundos
                if fila["fin"].startswith(hoy[:7]):
                    totales["mes"] += segundos
                if fila["fin"].startswith(hoy):
                    totales["hoy"] += segundos
    return totales
