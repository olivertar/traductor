"""Prueba la voz completa sobre una salida aislada, sin tocar el sonido real.

Uso: python -m pruebas.probar_voz audio.wav   (consume crédito de Soniox)
"""

import array
import asyncio
import sys
import wave

from traductor import enrutado, motor
from traductor.captura import capturar
from traductor.config import Config
from traductor.enrutado import nodos

FALSA = "prueba-auriculares"
# Nombres propios, para poder probar con la aplicación abierta.
ENTRADA = enrutado.ENTRADA = motor.ENTRADA = "prueba-entrada"
enrutado.ORIGINAL = "prueba-original"


async def principal(ruta: str) -> None:
    creador = await asyncio.create_subprocess_exec(
        "pw-cli", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL)
    creador.stdin.write(
        "create-node adapter {{ factory.name=support.null-audio-sink node.name={} "
        "media.class=Audio/Sink audio.position=[FL FR] }}\n".format(FALSA).encode())
    while FALSA not in await nodos():
        await asyncio.sleep(0.1)

    frases = []
    m = motor.Motor(Config(con_voz=True, pausa=60),
                  lambda s: s.terminado and frases.append((s.firme, s.traducido)),
                  lambda e, d: print("·", d), FALSA)
    tarea = asyncio.create_task(m.ejecutar())
    while not m.lector or "traductor-voz" not in await nodos():
        await asyncio.sleep(0.1)
        if tarea.done():
            tarea.result()
    lector = m.lector

    mezcla = bytearray()

    async def grabar() -> None:
        async for bloque in capturar(FALSA):
            mezcla.extend(bloque)

    grabacion = asyncio.create_task(grabar())
    await asyncio.sleep(2)
    sonido = await asyncio.create_subprocess_exec("pw-play", "--target", ENTRADA, ruta)
    await sonido.wait()
    fin_original = len(mezcla)
    await asyncio.sleep(14)  # La voz termina después que el original.
    m.detener()
    await tarea
    grabacion.cancel()
    await asyncio.gather(grabacion, return_exceptions=True)
    creador.terminate()
    await creador.wait()

    with wave.open(".pruebas-audio/mezcla.wav", "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(mezcla)
    pico = lambda b: max(map(abs, array.array("h", bytes(b))), default=0)
    print("\n".join(f"{'es' if t else '--'} {f}" for f, t in frases))
    print("frases sin traducir (posible eco):", sum(not t for _, t in frases))
    print("espera de la voz por frase:", [round(e, 1) for e in lector.esperas],
          "saltadas:", lector.saltadas)
    print("pico del original solo (1.er segundo):", pico(mezcla[64000:96000]),
          "| pico con voz tras acabar el original:", pico(mezcla[fin_original:]))
    print("restos:", [n for n in await nodos() if n.startswith("prueba-")])


asyncio.run(asyncio.wait_for(principal(sys.argv[1]), 900))
