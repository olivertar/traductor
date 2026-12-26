"""Términos de uso y pestaña "Acerca de"."""

from . import __version__

# Al cambiar el fondo de los términos, subir el número: se vuelve a pedir aceptarlos.
VERSION_TERMINOS = 2

TERMINOS = """
<h2>Términos de uso</h2>
<p><b>Traductor es un programa experimental. Lo usas bajo tu propio riesgo.</b></p>

<h3>1. Sin garantías</h3>
<p>El programa se ofrece tal cual, sin garantía de ningún tipo. Puede fallar, cortarse,
cambiar o dejar de funcionar. Las traducciones son automáticas y pueden tener errores,
omisiones o frases con un sentido distinto al original. No te bases solo en ellas para
decisiones médicas, legales, económicas, de seguridad ni otras importantes.</p>

<h3>2. Sin relación con Soniox</h3>
<p>Traductor es un proyecto independiente. No está hecho, patrocinado, respaldado ni revisado
por Soniox, y sus autores no tienen ninguna relación con esa empresa. "Soniox" es una marca de
su propietario y aquí solo se nombra para indicar qué servicio se utiliza.</p>

<h3>3. Tu cuenta y tus gastos</h3>
<p>Necesitas tu propia cuenta de Soniox y aceptas sus condiciones directamente con ellos. Todo el
consumo hecho con tu clave lo pagas tú, también si el programa falla o se queda abierto. El gasto,
el saldo y los avisos que muestra son orientativos: lo que vale es la consola de Soniox. Pon allí
un límite de gasto. El modo llamada usa dos conexiones y puede gastar hasta el doble.</p>

<h3>4. Tu audio y tu privacidad</h3>
<p>Mientras traduce, el programa envía a Soniox <b>todo el sonido que reproduce tu ordenador</b>,
incluidas las voces de otras personas en llamadas y reuniones. Soniox trata ese audio según su propia
política de privacidad.</p>
<p><b>Solo si activas el modo llamada</b>, captura también tu micrófono y lo envía a Soniox. Mientras dura,
las aplicaciones que usen el micrófono reciben tu voz traducida al inglés en lugar de la tuya. Al terminar,
vuelven a recibir tu voz directa. Una traducción equivocada puede decir algo que no has dicho.</p>
<p><b>Solo si pulsas Guardar</b>, el texto original y su traducción se guardan en un archivo de tu
ordenador, sin audio. Tú decides qué haces con ese archivo y eres responsable de él.</p>
<p>Las claves, las preferencias y el registro de consumo se guardan en tu ordenador. El programa no
envía datos a sus autores.</p>

<h3>5. Tu responsabilidad</h3>
<p>Te corresponde a ti usar el programa de forma legal: avisar a los participantes de una llamada de
que se traduce y, si es el caso, de que se guarda, y obtener su permiso cuando haga falta, y respetar los derechos de autor, las normas de tu empresa y
las condiciones de los servicios que traduzcas.</p>

<h3>6. Límite de responsabilidad</h3>
<p>Hasta donde permita la ley, los autores no responden de daños, gastos, pérdida de datos o
reclamaciones derivados del uso del programa o de no poder usarlo. Nada de esto limita los derechos
que la ley te reconoce y a los que no se puede renunciar.</p>
"""

ACERCA = f"""
<h2>Traductor <small>{__version__} · experimental</small></h2>
<p>Muestra en español, con subtítulos y voz opcional, lo que suena en tu ordenador: vídeos,
cursos, directos o llamadas.</p>

<h3>Para qué se hizo</h3>
<p>Hay muchísimo contenido en inglés, y a muchas personas les cuesta reconocer los sonidos del
idioma cuando alguien habla. Traductor nació para poder seguir ese contenido sin depender de que
cada página ofrezca subtítulos o doblaje.</p>

<h3>Cómo funciona</h3>
<ol>
<li>Captura el sonido que sale por tus altavoces o auriculares.</li>
<li>Lo envía a Soniox, un servicio externo de pago, que lo transcribe y lo traduce.</li>
<li>Muestra la traducción en la ventana según llega.</li>
<li>Si activas la voz, baja el volumen del original y lee la traducción. La voz se genera en tu
ordenador, sin enviar nada más.</li>
</ol>
<p>El micrófono solo se usa en el modo llamada, que hay que activar cada vez: traduce tu voz y los demás te
oyen en inglés. Con Guardar, la conversación queda en un archivo de texto en tu ordenador.</p>
<p>Se desconecta tras un rato de silencio para no gastar. La música también cuenta como sonido:
pulsa Parar cuando no lo uses.</p>

<h3>Independiente de Soniox</h3>
<p>Este proyecto no tiene ninguna relación con Soniox. Se usa con tu propia cuenta y bajo tu propio
riesgo.</p>

<h3>Licencia</h3>
<p>Software libre, con licencia GPL-3.0 o posterior.</p>

<h3>Hecho con</h3>
<p>Python (PSF), Piper (GPL-3.0), Qt para Python (LGPL-3.0), ONNX Runtime (MIT), NumPy y websockets (BSD), y
PipeWire.</p>
<p>Voces de Piper: davefx (CC0), sharvard (CC BY 3.0, Universidad de Edimburgo), ald (Unlicense),
claude (Apache 2.0) y daniela (CC BY-SA 4.0, OpenSLR 61). En inglés, john y ljspeech (dominio público). Se descargan al elegirlas.</p>
"""

EN_TERMINAL = ("Antes de usar Traductor hay que aceptar los términos de uso.\n"
               "Ábrelo una vez con ventana, o léelos con --terminos y acéptalos con "
               "--aceptar-terminos.")
