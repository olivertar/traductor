# Traductor

**Subtítulos en español, y voz opcional, de todo lo que suena en tu PC con Linux.**

![Ventana de Traductor con un subtítulo en español y el original en inglés debajo](docs/captura.png)

*Ventana de la aplicación con un texto de ejemplo.*

Vídeos, cursos, directos, llamadas: si suena en el ordenador, Traductor lo escucha y te lo muestra en
español en una ventana flotante. Si quieres, también te lo lee en voz alta.

Hay muchísimo contenido en inglés, y a muchas personas nos cuesta entenderlo cuando alguien habla.
Este programa nació para poder seguirlo sin depender de que cada página ofrezca subtítulos o doblaje.

- Funciona con cualquier aplicación: navegador, reproductor, videollamadas.
- No captura el micrófono, solo lo que sale por los altavoces o auriculares. La única excepción es el
  modo llamada, experimental, que hay que iniciar a propósito.
- Voces en español de España, México y Argentina, generadas en tu propio ordenador.
- Muestra también el texto original, si lo activas.
- Enseña el gasto aproximado y se desconecta solo cuando hay silencio.

> [!WARNING]
> **Programa experimental: úsalo bajo tu propio riesgo.** Se ofrece tal cual, sin garantía de ningún
> tipo. Las traducciones son automáticas y pueden tener errores: no te bases solo en ellas para
> decisiones médicas, legales, económicas o de seguridad.
>
> - **Cuesta dinero.** Necesitas tu propia cuenta de [Soniox](https://soniox.com), un servicio externo
>   de pago, y todo el consumo hecho con tu clave lo pagas tú. Pon un límite de gasto en su consola.
> - **Envía audio a internet.** Mientras traduce, todo lo que suena en tu PC va a Soniox, incluidas las
>   voces de otras personas. En una llamada, avisa y pide permiso cuando haga falta.
> - **Es independiente.** Este proyecto no tiene ninguna relación con Soniox.
>
> Los términos completos se muestran y se aceptan en el primer arranque.

## Instalación

Necesitas un PC de 64 bits (amd64) con PipeWire 1.4 y WirePlumber 0.5 o posteriores. El paquete se ha
probado en **Ubuntu 26.04** y **Debian 13**. Ubuntu 24.04 trae versiones más antiguas y no sirve.

1. Descarga el `.deb` de la [última versión](https://github.com/olivertar/traductor/releases/latest).
2. Instálalo desde la carpeta de descargas: `sudo apt install ./traductor_0.2.0_amd64.deb`
3. Abre **Traductor** desde el menú de aplicaciones.
4. Pega tu clave de [Soniox](https://console.soniox.com/api-keys/) en Ajustes, pestaña Soniox.

Con una clave de organización (opcional) también muestra el crédito y avisa en la ventana
cuando quedan 30 minutos o menos. Sin ella solo puede avisar al agotarse.

La ventana se arrastra desde cualquier punto y cambia de tamaño por la esquina.

## Cómo funciona

`pw-record` captura la salida de audio, Soniox la transcribe y traduce, y Piper lee
las frases en local. Con la voz activada, las aplicaciones suenan en una salida virtual
que se reenvía bajita a los auriculares; la voz va directa a ellos, así que no hay eco.
Mientras tanto, las teclas de volumen solo cambian el original: el volumen y la velocidad
de la voz están en Ajustes.

## Modo llamada (experimental)

Pulsa **Llamada**: oyes al otro en español y él te oye en inglés, con voz sintética. Ponte auriculares, no hables
durante los dos segundos en que mide el ruido y entra en la llamada como siempre. No hay que cambiar nada en
Meet, Zoom o Teams: Traductor redirige solo el sonido y el micrófono de las aplicaciones, y lo deshace al salir.
Probado en una llamada de Meet con Chrome eligiendo los dispositivos a mano; la redirección automática solo se
ha probado con aplicaciones simuladas. Si no funciona, elige en la llamada el micrófono «Traductor (micrófono)» y
el altavoz «Traductor».

- **Silenciar** deja de enviar tu voz. Debajo del subtítulo ves lo que oye el otro.
- Hay unos segundos de retraso en cada sentido: habla con frases cortas.
- Envía también tu voz a Soniox y puede costar hasta el doble. Avisa a los demás y pide permiso.
- En la terminal: `--llamada`, con `--voz-inglesa mujer` y `--microfono NOMBRE` opcionales.

## Guardar la conversación

El botón **Guardar** (o `--guardar` en la terminal y en el modo llamada) escribe lo que se oye en
`Documentos/Traductor/FECHA_HORA.md`: hora, texto original y traducción. Es texto sencillo, listo para leerlo
o para pedirle un resumen a una IA. Está apagado cada vez que abres el programa, no guarda audio y el
archivo solo lo puede leer tu usuario. En una llamada, avisa y pide permiso.

En el modo llamada se distingue «Yo» de «Otro». Fuera de él no se separa quién habla ni se incluye tu voz.

## Coste y privacidad

- Soniox cobra todo el tiempo de conexión (unos 0,24 $/h), también el silencio. El
  programa se desconecta tras 30 s sin sonido, pero la música cuenta como sonido.
- El audio se envía a Soniox mientras el punto de estado está verde. En una llamada,
  avisa a los demás.
- La voz se genera en tu ordenador. ONNX Runtime, la biblioteca que la ejecuta, envía por defecto datos
  técnicos a Microsoft: Traductor lo desactiva. La versión 0.1.1 y anteriores no lo hacían.
- El código de Piper es GPL-3.0 y cada voz tiene su licencia: revísalas antes de
  distribuir el programa.

## Archivos

- Preferencias: `~/.config/traductor/config.json`
- Claves: `~/.config/traductor/claves.json` (solo legible por tu usuario). Para desarrollo
  también vale `SONIOX_API_KEY=...` en `.env`.
- Consumo: `~/.local/share/traductor/consumo.csv`
- Conversaciones guardadas: `~/Documentos/Traductor/`

## Desarrollo

    git clone https://github.com/olivertar/traductor.git
    cd traductor
    ./instalar.sh                             # añade "Traductor (desarrollo)" al menú
    .venv/bin/python -m traductor             # ventana
    .venv/bin/python -m traductor --terminal  # sin ventana (--original, --voz)
    .venv/bin/python -m traductor --consumo   # gasto aproximado
    .venv/bin/python -m traductor --terminos  # términos de uso
    ./empaquetar.sh                           # crea dist/traductor_VERSION_amd64.deb

Las dependencias van con versión exacta y huella SHA-256 en `requirements.txt`, y las voces en
`traductor/voces.py`: si un archivo no coincide, se rechaza. El paquete incluye su propio Python y
sus bibliotecas, que `apt` no actualiza por separado: instala las versiones nuevas. Su responsable se toma de la configuración de Git o de la
variable `MANTENEDOR`.

## Pruebas

    .venv/bin/python -m unittest pruebas.test_motor pruebas.test_llamada pruebas.test_conversacion pruebas.test_cuenta pruebas.test_terminos pruebas.test_voces pruebas.test_telemetria  # sin gasto
    .venv/bin/python -m pruebas.probar_voz audio.wav       # usa crédito
    .venv/bin/python -m pruebas.medir_retraso audio.wav    # usa crédito

## Quién lo ha hecho

Soy **Oliverio Gombert**, desarrollador full-stack especializado en Magento, en Barcelona. Trabajo en
[Orange Cat eCommerce](https://orangecat.es).

**¿Tienes una tienda online o un proyecto a medida en mente?** Hablemos:
[orangecat.es](https://orangecat.es). En [mi GitHub](https://github.com/olivertar) hay más proyectos
abiertos, entre ellos módulos para Magento 2 de B2B, catálogo e inteligencia artificial.

Si Traductor te resulta útil, una ⭐ ayuda a que otras personas lo encuentren. Para fallos e ideas,
abre una [incidencia](https://github.com/olivertar/traductor/issues).

## Licencia

GPL-3.0 o posterior. Texto completo en [LICENSE](LICENSE).
