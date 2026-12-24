# Traductor

> **Experimental.** Se usa bajo tu propio riesgo y con tu propia cuenta de Soniox. Este proyecto no
> tiene ninguna relación con Soniox. Los términos completos se aceptan en el primer arranque
> (`python -m traductor --terminos`).

Subtítulos en español, y voz opcional, de todo lo que suena en el PC: navegador,
llamadas, reproductores. Para Linux con PipeWire. Nunca captura el micrófono.

## Uso

1. `./instalar.sh`
2. Abre **Traductor (desarrollo)** desde el menú de aplicaciones.
3. Pega tu clave de [Soniox](https://console.soniox.com/api-keys/) en Ajustes, pestaña Soniox.

Con una clave de organización (opcional) también muestra el crédito y avisa en la ventana
cuando quedan 30 minutos o menos. Sin ella solo puede avisar al agotarse.

La ventana se arrastra desde cualquier punto y cambia de tamaño por la esquina.

    .venv/bin/python -m traductor             # ventana
    .venv/bin/python -m traductor --terminal  # sin ventana (--original, --voz)
    .venv/bin/python -m traductor --consumo   # gasto aproximado

## Paquete .deb

    ./empaquetar.sh                                        # crea dist/traductor_VERSION_amd64.deb
    sudo apt install ./dist/traductor_VERSION_amd64.deb

Incluye su propio Python. Necesita PipeWire 1.4 y WirePlumber 0.5 o posteriores: probado en
Debian 13 y Ubuntu 26.04. Ubuntu 24.04 trae versiones más antiguas y no sirve. El responsable del
paquete se toma de la configuración de Git o de la variable `MANTENEDOR`.

## Cómo funciona

`pw-record` captura la salida de audio, Soniox la transcribe y traduce, y Piper lee
las frases en local. Con la voz activada, las aplicaciones suenan en una salida virtual
que se reenvía bajita a los auriculares; la voz va directa a ellos, así que no hay eco.
Mientras tanto, las teclas de volumen solo cambian el original: el volumen y la velocidad
de la voz están en Ajustes.

## Coste y privacidad

- Soniox cobra todo el tiempo de conexión (unos 0,24 $/h), también el silencio. El
  programa se desconecta tras 30 s sin sonido, pero la música cuenta como sonido.
- El audio se envía a Soniox mientras el punto de estado está verde. En una llamada,
  avisa a los demás.
- El código de Piper es GPL-3.0 y cada voz tiene su licencia: revísalas antes de
  distribuir el programa.

## Archivos

- Preferencias: `~/.config/traductor/config.json`
- Claves: `~/.config/traductor/claves.json` (solo legible por tu usuario). Para desarrollo
  también vale `SONIOX_API_KEY=...` en `.env`.
- Consumo: `~/.local/share/traductor/consumo.csv`

## Pruebas

    .venv/bin/python -m unittest pruebas.test_motor pruebas.test_cuenta pruebas.test_terminos  # sin gasto
    .venv/bin/python -m pruebas.probar_voz audio.wav       # usa crédito
    .venv/bin/python -m pruebas.medir_retraso audio.wav    # usa crédito

## Licencia

GPL-3.0 o posterior. Texto completo en [LICENSE](LICENSE).
