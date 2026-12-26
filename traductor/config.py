"""Preferencias, clave y registro de consumo."""

import csv
import json
import os
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path

from .textos import VERSION_TERMINOS

RAIZ = Path(__file__).resolve().parent.parent
_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "traductor"
_DATOS = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "traductor"
RUTA_CONFIG = _CONFIG / "config.json"
RUTA_CLAVES = _CONFIG / "claves.json"
RUTA_CONSUMO = _DATOS / "consumo.csv"
# Instalado como paquete, la carpeta del programa es de solo lectura.
CARPETA_VOCES = RAIZ / "voces" if (RAIZ / "voces").is_dir() else _DATOS / "voces"
PRECIO_HORA = 0.24  # Dólares, medido con uso real. Soniox cobra por audio y por texto.

# Nombre visible -> (modelo de Piper, número de hablante)
VOCES = {
    "España, hombre": ("es_ES-davefx-medium", None),
    "España, hombre 2": ("es_ES-sharvard-medium", 0),
    "España, mujer": ("es_ES-sharvard-medium", 1),
    "México, hombre": ("es_MX-ald-medium", None),
    "México, mujer": ("es_MX-claude-high", None),
    "Argentina, mujer": ("es_AR-daniela-high", None),
}
# Para el modo llamada: lo que oye la otra persona. Entrenadas con audio de dominio público.
VOCES_INGLESAS = {
    "hombre": ("en_US-john-medium", None),
    "mujer": ("en_US-ljspeech-medium", None),
}


class FaltaClave(Exception):
    pass


@dataclass
class Config:
    con_original: bool = False
    con_voz: bool = False
    voz: str = "España, hombre"
    voz_inglesa: str = "hombre"  # La que oye la otra persona en una llamada.
    velocidad_voz: int = 100
    acelerar_voz: bool = True
    volumen_original: int = 40
    volumen_voz: int = 100
    tamano_letra: int = 22
    lineas: int = 2
    opacidad: int = 75
    pausa: int = 30
    geometria: list[int] | None = None
    terminos: int = 0  # Versión de los términos aceptada.
    terminos_fecha: str = ""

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
        if config.voz_inglesa not in VOCES_INGLESAS:
            config.voz_inglesa = cls.voz_inglesa
        return config

    @property
    def terminos_al_dia(self) -> bool:
        return self.terminos == VERSION_TERMINOS

    def aceptar_terminos(self) -> None:
        self.terminos = VERSION_TERMINOS
        self.terminos_fecha = datetime.now().isoformat(timespec="seconds")
        self.guardar()

    def guardar(self) -> None:
        RUTA_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        temporal = RUTA_CONFIG.with_suffix(".tmp")
        temporal.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2))
        temporal.replace(RUTA_CONFIG)


def _leer_claves() -> dict[str, str]:
    try:
        datos = json.loads(RUTA_CLAVES.read_text())
        return {k: v for k, v in datos.items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}


def guardar_clave(nombre: str, valor: str) -> None:
    """`nombre` es "proyecto" o "organizacion". Un valor vacío la borra."""
    claves = _leer_claves()
    claves.pop(nombre, None)
    if valor:
        claves[nombre] = valor
    RUTA_CLAVES.parent.mkdir(parents=True, exist_ok=True)
    temporal = RUTA_CLAVES.with_suffix(".tmp")
    temporal.unlink(missing_ok=True)
    # Se crea ya privado: solo este usuario puede leerlo.
    with open(os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as archivo:
        json.dump(claves, archivo)
    temporal.replace(RUTA_CLAVES)


def leer_clave() -> str:
    if clave := _leer_claves().get("proyecto"):
        return clave
    archivo = RAIZ / ".env"  # Alternativa para desarrollo.
    if archivo.exists():
        for linea in archivo.read_text().splitlines():
            nombre, _, valor = linea.partition("=")
            if nombre.strip() == "SONIOX_API_KEY" and valor.strip():
                return valor.strip().strip("\"'")
    raise FaltaClave("Falta la clave de Soniox. Añádela en Ajustes, pestaña Soniox.")


def leer_clave_organizacion() -> str:
    return _leer_claves().get("organizacion", "")


def coste(segundos: float) -> float:
    return segundos / 3600 * PRECIO_HORA


def minutos_restantes(disponible: float, segundos_en_curso: float) -> float:
    """Soniox puede no descontar la conexión abierta hasta que termina: se resta aquí."""
    return max(0.0, disponible - coste(segundos_en_curso)) / PRECIO_HORA * 60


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
