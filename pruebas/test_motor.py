"""Pruebas sin gasto: servidor de Soniox y audio simulados.

Uso: python -m unittest pruebas.test_motor
"""

import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

from websockets.asyncio.server import serve

from traductor import config, motor, soniox
from traductor.captura import BYTES_BLOQUE
from traductor.voz import Lector, aceleracion, sin_silencios

RUIDO = b"\x00\x10" * (BYTES_BLOQUE // 2)
SILENCIO = bytes(BYTES_BLOQUE)


def tokens(*partes, estado="translation"):
    return json.dumps({"tokens": [
        {"text": p, "is_final": True, "translation_status": estado, "end_ms": 100}
        for p in partes]})


async def audio(_salida=None, ruido=40, total=10_000):
    for i in range(total):
        await asyncio.sleep(0.005)
        yield RUIDO if i < ruido else SILENCIO


class PruebasMotor(unittest.IsolatedAsyncioTestCase):
    async def correr(self, atender, segundos=8, **ajustes):
        frases, estados = [], []
        with tempfile.TemporaryDirectory() as datos:
            ruta = config.Path(datos) / "consumo.csv"
            async with serve(atender, "127.0.0.1", 0) as servidor:
                puerto = servidor.sockets[0].getsockname()[1]
                with (mock.patch.object(soniox, "URL", f"ws://127.0.0.1:{puerto}"),
                      mock.patch.object(motor, "capturar", ajustes.pop("audio", audio)),
                      mock.patch.object(motor, "leer_clave", lambda: "x"),
                      mock.patch.object(config, "RUTA_CONSUMO", ruta)):
                    m = motor.Motor(config.Config(**ajustes),
                                    lambda s: s.terminado and frases.append(s),
                                    lambda e, d: estados.append(e))
                    self.motor = m
                    tarea = asyncio.create_task(m.ejecutar())
                    await asyncio.wait({tarea}, timeout=segundos)
                    if not tarea.done():
                        m.detener()
                    try:
                        await asyncio.wait_for(tarea, 6)
                    finally:
                        self.filas = ruta.read_text().splitlines() if ruta.exists() else []
        return frases, estados

    async def test_corta_por_frases_y_respeta_decimales(self):
        async def atender(ws):
            await ws.recv()
            await ws.send(tokens("Version", " 3", ".", "5", " works", ".", " Yes", ".", estado="original"))
            await ws.send(tokens("La versión", " 3", ".", "5", " funciona", ".", " Sí", "."))
            async for mensaje in ws:
                if mensaje == "":
                    await ws.send('{"tokens": [], "finished": true}')
                    return
        frases, estados = await self.correr(atender, 2, pausa=1)
        self.assertEqual([f.firme for f in frases], ["La versión 3.5 funciona.", "Sí."])
        self.assertEqual([f.original for f in frases], ["Version 3.5 works.", "Yes."])
        self.assertEqual(estados, ["esperando", "traduciendo", "pausa"])
        self.assertEqual(len(self.filas), 2)  # Cabecera y una conexión.

    async def test_reconecta_tras_un_corte(self):
        conexiones = []

        async def atender(ws):
            conexiones.append(ws)
            await ws.recv()
            if len(conexiones) == 1:
                await ws.recv()
                ws.transport.abort()
                return
            await ws.send(tokens("Sigo aquí", "."))
            async for mensaje in ws:
                if mensaje == "":
                    await ws.send('{"finished": true}')
                    return

        async def continuo(salida=None):
            async for bloque in audio(salida, ruido=10_000):
                yield bloque
        frases, estados = await self.correr(atender, 3, audio=continuo)
        self.assertIn("reconectando", estados)
        self.assertEqual([f.firme for f in frases], ["Sigo aquí."])
        self.assertEqual(len(conexiones), 2)

    async def test_sin_saldo_a_mitad_se_detiene(self):
        async def atender(ws):
            await ws.recv()
            await ws.send(tokens("Hola", "."))
            await ws.send('{"error_code": 402, "error_type": "organization_balance_exhausted", '
                          '"error_message": "x"}')
        with self.assertRaises(soniox.ErrorSoniox) as fallo:
            await self.correr(atender)
        self.assertEqual(fallo.exception.codigo, 402)

    async def test_clave_incorrecta_se_detiene(self):
        intentos = []

        async def atender(ws):
            intentos.append(1)
            await ws.recv()
            await ws.send('{"error_code": 401, "error_message": "Incorrect API key"}')
        with self.assertRaises(soniox.ErrorSoniox):
            await self.correr(atender)
        self.assertEqual(len(intentos), 1)


class PruebasVoz(unittest.TestCase):
    def test_salta_lo_muy_atrasado_y_junta_el_resto(self):
        lector = Lector(config.Config(), "x")
        for texto in ("uno", "dos", "...", "tres"):
            lector.decir(texto)
        lector._pendientes[0] = (lector._pendientes[0][0] - 60, "uno")
        self.assertEqual(lector._siguiente()[1], "dos tres")
        self.assertEqual(lector.saltadas, 1)
        self.assertIsNone(lector._siguiente())

    def test_acelera_al_atrasarse(self):
        ritmos = [aceleracion(s) for s in (0, 3, 5, 9)]
        self.assertEqual(ritmos, sorted(ritmos))
        self.assertEqual(ritmos[0], 1)

    def test_recorta_el_silencio_de_los_extremos(self):
        audio = bytes(20_000) + b"\x00\x10" * 1000 + bytes(20_000)
        self.assertEqual(len(sin_silencios(audio, 1000, 0)), 2 * (1000 + 30 + 29))
        self.assertEqual(sin_silencios(bytes(100), 1000, 0.1), b"")


if __name__ == "__main__":
    unittest.main()
