"""Subtítulos y voz en español de lo que suena en el PC."""

import argparse
import sys

from .config import Config, consumo, coste


def mostrar_consumo() -> None:
    for nombre, segundos in consumo().items():
        print(f"{nombre:>5}: {segundos / 60:7.1f} min  {coste(segundos):8.4f} $ (aprox.)")


def main() -> None:
    parser = argparse.ArgumentParser(prog="traductor", description=__doc__)
    parser.add_argument("--terminal", action="store_true", help="sin ventana, en la terminal")
    parser.add_argument("--consumo", action="store_true", help="muestra lo gastado y sale")
    parser.add_argument("--original", action="store_true", help="muestra también el inglés")
    parser.add_argument("--voz", action="store_true", help="lee la traducción en voz alta")
    parser.add_argument("--pausa", type=int, metavar="SEG",
                        help="segundos de silencio antes de desconectar")
    parser.add_argument("--salida", help="captura una salida de audio concreta (pruebas)")
    opciones = parser.parse_args()

    if opciones.consumo:
        return mostrar_consumo()
    config = Config.cargar()
    if opciones.terminal:
        config.con_original = opciones.original
        config.con_voz = opciones.voz
        if opciones.pausa:
            config.pausa = opciones.pausa
        from .terminal import ejecutar

        return ejecutar(config, opciones.salida)

    config.con_original |= opciones.original
    config.con_voz |= opciones.voz
    from .ventana import ejecutar

    sys.exit(ejecutar(config, opciones.salida))


if __name__ == "__main__":
    main()
