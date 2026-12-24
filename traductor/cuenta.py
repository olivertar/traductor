"""Consultas a la cuenta de Soniox: validez de la clave, gasto real y saldo."""

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

API = "https://api.soniox.com/v1/"
URL_CLAVES = "https://console.soniox.com/api-keys/"
URL_CONSOLA = "https://console.soniox.com/"
URL_RECARGA = "https://console.soniox.com/org/billing/overview/"


class ErrorCuenta(Exception):
    """Mensaje listo para mostrar al usuario."""


@dataclass
class Gasto:
    hoy: float
    mes: float


@dataclass
class Saldo:
    disponible: float
    agotado: bool
    recarga_automatica: bool


def _pedir(ruta: str, clave: str, **parametros) -> dict:
    url = API + ruta + ("?" + urllib.parse.urlencode(parametros) if parametros else "")
    try:
        # Una clave con caracteres raros no puede viajar en una cabecera.
        clave.encode("ascii")
        peticion = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {clave}", "User-Agent": "traductor"})
        with urllib.request.urlopen(peticion, timeout=10) as respuesta:
            return json.load(respuesta)
    except urllib.error.HTTPError as error:
        mensajes = {401: "Soniox no reconoce esta clave.",
                    403: "Esta clave no tiene permiso para esta consulta.",
                    429: "Demasiadas consultas seguidas. Prueba en un minuto."}
        raise ErrorCuenta(
            mensajes.get(error.code, f"Soniox respondió con el error {error.code}.")) from None
    except (UnicodeEncodeError, ValueError):
        raise ErrorCuenta("La clave o la respuesta de Soniox no es válida.") from None
    except OSError:
        raise ErrorCuenta("No se pudo conectar con Soniox.") from None


def comprobar_clave(clave: str) -> None:
    _pedir("models", clave)


def consultar_gasto(clave: str) -> Gasto:
    """Gasto real del proyecto. Soniox agrupa por días en hora UTC."""
    ahora = datetime.now(UTC)
    formato = "%Y-%m-%dT00:00:00Z"
    total = _pedir("usage/summary", clave,
                   start_time=ahora.replace(day=1).strftime(formato),
                   end_time=(ahora + timedelta(days=1)).strftime(formato))["total"]
    por_dia = dict(zip(total["days"], map(float, total["cost_usd"])))
    return Gasto(por_dia.get(ahora.date().isoformat(), 0.0), float(total["total_cost_usd"]))


def consultar_saldo(clave_organizacion: str) -> Saldo:
    datos = _pedir("organization/balance", clave_organizacion)
    return Saldo(float(datos["available_balance_usd"]), bool(datos["balance_exhausted"]),
                 bool(datos["autopay_enabled"]))
