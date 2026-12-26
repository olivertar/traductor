"""Subtítulos y voz en español de lo que suena en el PC."""

import argparse
import html
import re
import sys

from .config import VOCES_INGLESAS, Config, consumo, coste
from .textos import EN_TERMINAL, TERMINOS


def mostrar_consumo() -> None:
    for nombre, segundos in consumo().items():
        print(f"{nombre:>5}: {segundos / 60:7.1f} min  {coste(segundos):8.4f} $ (aprox.)")


def main() -> None:
    parser = argparse.ArgumentParser(prog="traductor", description=__doc__)
    parser.add_argument("--terminal", action="store_true", help="sin ventana, en la terminal")
    parser.add_argument("--consumo", action="store_true", help="muestra lo gastado y sale")
    parser.add_argument("--original", action="store_true", help="muestra también el inglés")
    parser.add_argument("--voz", action="store_true", help="lee la traducción en voz alta")
    parser.add_argument("--guardar", action="store_true",
                        help="guarda la conversación en un archivo de texto")
    parser.add_argument("--pausa", type=int, metavar="SEG",
                        help="segundos de silencio antes de desconectar")
    parser.add_argument("--salida", help="captura una salida de audio concreta (pruebas)")
    parser.add_argument("--terminos", action="store_true", help="muestra los términos de uso y sale")
    parser.add_argument("--aceptar-terminos", action="store_true",
                        help="acepta los términos de uso y sale")
    parser.add_argument("--llamada", action="store_true",
                        help="traduce una llamada en los dos sentidos (experimental, usa el micrófono)")
    parser.add_argument("--voz-inglesa", choices=VOCES_INGLESAS,
                        help="voz que oye la otra persona en una llamada")
    parser.add_argument("--microfono", help="micrófono concreto para la llamada")
    opciones = parser.parse_args()

    if opciones.consumo:
        return mostrar_consumo()
    if opciones.terminos:
        return print(html.unescape(re.sub(r"<[^>]+>", "", TERMINOS)).strip())
    config = Config.cargar()
    if opciones.aceptar_terminos:
        config.aceptar_terminos()
        return print("Términos aceptados.")
    if opciones.llamada:
        if not config.terminos_al_dia:
            sys.exit(EN_TERMINAL)
        if opciones.pausa:
            config.pausa = opciones.pausa
        from .llamada import ejecutar

        config.voz_inglesa = opciones.voz_inglesa or config.voz_inglesa
        return ejecutar(config, opciones.microfono, opciones.salida, opciones.guardar)
    if opciones.terminal:
        if not config.terminos_al_dia:
            sys.exit(EN_TERMINAL)
        config.con_original = opciones.original
        config.con_voz = opciones.voz
        if opciones.pausa:
            config.pausa = opciones.pausa
        from .terminal import ejecutar

        return ejecutar(config, opciones.salida, opciones.guardar)

    config.con_original |= opciones.original
    config.con_voz |= opciones.voz
    from .ventana import ejecutar

    sys.exit(ejecutar(config, opciones.salida, opciones.guardar))


if __name__ == "__main__":
    main()
