"""Ventana flotante de subtítulos."""

import asyncio
import ctypes
import os
import signal
import sys
import threading
import time

from PySide6.QtCore import QLockFile, QObject, QPointF, QRect, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSizeGrip, QSlider,
    QSpinBox, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from . import cuenta
from .config import (
    PRECIO_HORA, RAIZ, VOCES, VOCES_INGLESAS, Config, FaltaClave, consumo, coste, guardar_clave,
    leer_clave, leer_clave_organizacion, minutos_restantes,
)
from .conversacion import Conversacion, carpeta_conversaciones, preparar_carpeta
from .llamada import OTRO, YO, Llamada
from .motor import Motor
from .soniox import Bloque, ErrorSoniox, Subtitulo
from .textos import ACERCA, TERMINOS

MINUTOS_AVISO = 30  # Saldo a partir del que se avisa.
SEGUNDOS_VISIBLE = 8  # Tras este silencio se borra el último subtítulo.
COLORES = {
    "parado": "#9aa0a6", "esperando": "#8ab4f8", "traduciendo": "#81c995",
    "pausa": "#8ab4f8", "reconectando": "#fdd663", "error": "#f28b82",
}
# En una llamada hay un estado por sentido: se muestra el primero de esta lista.
PRIORIDAD = ("reconectando", "traduciendo", "esperando", "pausa")


class Puente(QObject):
    """Lleva los avisos del hilo del motor al de la ventana."""

    subtitulo = Signal(str, object)  # Quién habla y qué dice.
    estado = Signal(str, str, str)
    fin = Signal(object)
    saldo = Signal(object)
    sin_guardar = Signal(str)


class Texto(QWidget):
    """Dibuja solo las últimas líneas; cada frase empieza en línea nueva."""

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.vaciar()

    def vaciar(self) -> None:
        self.anterior = self.actual = self.original = self.mensaje = ""
        self.update()

    def poner(self, sub: Subtitulo) -> None:
        self.mensaje = ""
        self.original = sub.transcripcion
        if sub.terminado:
            self.anterior, self.actual = sub.firme, ""
        else:
            self.actual = (sub.firme + sub.provisional).strip()
        self.update()

    def avisar(self, mensaje: str) -> None:
        self.vaciar()
        self.mensaje = mensaje

    def _lineas(self, texto: str, fuente: QFont) -> list[str]:
        opcion = QTextOption()
        opcion.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        lineas = []
        for parrafo in filter(None, texto.split("\n")):
            diseno = QTextLayout(parrafo, fuente)
            diseno.setTextOption(opcion)
            diseno.beginLayout()
            while (linea := diseno.createLine()).isValid():
                linea.setLineWidth(max(self.width() - 8, 50))
                inicio, largo = linea.textStart(), linea.textLength()
                lineas.append(parrafo[inicio:inicio + largo].strip())
            diseno.endLayout()
        return lineas

    def paintEvent(self, _evento) -> None:
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.TextAntialiasing)
        grande = QFont(self.font())
        grande.setPointSize(self.config.tamano_letra)
        grande.setWeight(QFont.DemiBold)
        pequena = QFont(self.font())
        pequena.setPointSize(max(9, round(self.config.tamano_letra * 0.6)))

        base = self.height()
        if self.config.con_original and self.original and not self.mensaje:
            base = self._pintar(pintor, self._lineas(self.original, pequena)[-1:],
                                pequena, QColor("#bdc1c6"), base) - 2
        texto = self.mensaje or f"{self.anterior}\n{self.actual}"
        color = QColor("#bdc1c6") if self.mensaje else QColor("white")
        self._pintar(pintor, self._lineas(texto, grande)[-self.config.lineas:],
                     grande, color, base)

    def _pintar(self, pintor, lineas, fuente, color, base) -> int:
        pintor.setFont(fuente)
        medidas = pintor.fontMetrics()
        for linea in reversed(lineas):
            x = (self.width() - medidas.horizontalAdvance(linea)) / 2
            y = base - medidas.descent()
            pintor.setPen(QColor(0, 0, 0, 200))
            pintor.drawText(QPointF(x + 1.5, y + 1.5), linea)
            pintor.setPen(color)
            pintor.drawText(QPointF(x, y), linea)
            base -= medidas.height()
        return base


class Ajustes(QDialog):
    def __init__(self, ventana: "Ventana", en_soniox: bool = False):
        super().__init__(ventana)
        self.ventana, c = ventana, ventana.config
        self.setWindowTitle("Ajustes del traductor")
        self.setMinimumSize(760, 680)
        letra = QFont(self.font())
        letra.setPointSize(13)
        self.setFont(letra)
        formulario = self._formulario()

        original = QCheckBox("Mostrar también el inglés")
        original.setChecked(c.con_original)
        original.toggled.connect(lambda v: self._poner("con_original", v))
        formulario.addRow("Subtítulos", original)
        formulario.addRow("Tamaño de letra", self._numero("tamano_letra", 12, 60))
        formulario.addRow("Líneas", self._numero("lineas", 1, 5))
        formulario.addRow("Fondo", self._barra("opacidad", 0, 100))

        voz = QComboBox()
        voz.addItems(list(VOCES))
        voz.setCurrentText(c.voz)
        voz.currentTextChanged.connect(lambda v: self._poner("voz", v, True))
        formulario.addRow("Voz", voz)
        inglesa = QComboBox()
        inglesa.addItems(list(VOCES_INGLESAS))
        inglesa.setCurrentText(c.voz_inglesa)
        inglesa.setToolTip("La que oyen los demás. Se aplica en la próxima llamada.")
        inglesa.currentTextChanged.connect(lambda v: self._poner("voz_inglesa", v))
        formulario.addRow("Tu voz en llamadas", inglesa)
        formulario.addRow("Velocidad de la voz", self._barra("velocidad_voz", 60, 150))
        acelerar = QCheckBox("Acelerar un poco cuando se retrasa")
        acelerar.setChecked(c.acelerar_voz)
        acelerar.toggled.connect(lambda v: self._poner("acelerar_voz", v))
        formulario.addRow("", acelerar)
        formulario.addRow("Volumen de la voz", self._barra("volumen_voz", 10, 100, True))
        formulario.addRow("Volumen del original", self._barra("volumen_original", 0, 100, True))
        formulario.addRow("Pausar tras silencio (s)", self._numero("pausa", 5, 600))

        carpeta = QPushButton("Abrir carpeta")
        carpeta.setAutoDefault(False)
        carpeta.clicked.connect(ventana.abrir_conversaciones)
        formulario.addRow("Conversaciones", carpeta)

        nota = QLabel("El original solo se baja con la voz activada. La primera vez que "
                      "eliges una voz nueva se descarga (60-110 MB).")
        nota.setWordWrap(True)
        botones = QDialogButtonBox(QDialogButtonBox.Close)
        botones.button(QDialogButtonBox.Close).setText("Cerrar")
        botones.rejected.connect(self.accept)
        general = QWidget()
        caja = QVBoxLayout(general)
        caja.setContentsMargins(20, 18, 20, 14)
        caja.setSpacing(16)
        caja.addLayout(formulario)
        caja.addWidget(nota)
        caja.addStretch()
        pestanas = QTabWidget()
        pestanas.addTab(general, "Subtítulos y voz")
        pestanas.addTab(PestanaSoniox(ventana, self._formulario()), "Soniox")
        pestanas.addTab(self._acerca(), "Acerca de")
        pestanas.setCurrentIndex(1 if en_soniox else 0)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(16, 16, 16, 16)
        caja.addWidget(pestanas)
        caja.addWidget(botones)

    def _acerca(self) -> QWidget:
        pagina = QWidget()
        ver = QPushButton("Ver los términos de uso")
        ver.setAutoDefault(False)
        ver.clicked.connect(lambda: Terminos(self, pedir=False).exec())
        caja = QVBoxLayout(pagina)
        caja.addWidget(visor(ACERCA), 1)
        caja.addWidget(ver, 0, Qt.AlignLeft)
        return pagina

    @staticmethod
    def _formulario() -> QFormLayout:
        formulario = QFormLayout()
        formulario.setVerticalSpacing(14)
        formulario.setHorizontalSpacing(20)
        return formulario

    def _poner(self, nombre: str, valor, audio: bool = False) -> None:
        setattr(self.ventana.config, nombre, valor)
        self.ventana.config_cambiada(audio)

    def _numero(self, nombre: str, minimo: int, maximo: int) -> QSpinBox:
        campo = QSpinBox(minimum=minimo, maximum=maximo)
        campo.setValue(getattr(self.ventana.config, nombre))
        campo.valueChanged.connect(lambda v: self._poner(nombre, v))
        return campo

    def _barra(self, nombre: str, minimo: int, maximo: int, audio: bool = False) -> QWidget:
        barra = QSlider(Qt.Horizontal, minimum=minimo, maximum=maximo)
        barra.setMinimumWidth(240)
        barra.setValue(getattr(self.ventana.config, nombre))
        cifra = QLabel(f"{barra.value()} %")
        cifra.setMinimumWidth(60)
        cifra.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def cambiar(valor: int) -> None:
            cifra.setText(f"{valor} %")
            self._poner(nombre, valor, audio)

        barra.valueChanged.connect(cambiar)
        fila = QWidget()
        caja = QHBoxLayout(fila)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.addWidget(barra, 1)
        caja.addWidget(cifra)
        return fila


def visor(html: str) -> QTextBrowser:
    texto = QTextBrowser()
    texto.setHtml(html)
    texto.setFrameShape(QFrame.NoFrame)
    texto.document().setDocumentMargin(16)
    return texto


class Terminos(QDialog):
    """Con `pedir`, exige aceptarlos; si no, solo los muestra."""

    def __init__(self, padre: QWidget | None = None, pedir: bool = True):
        super().__init__(padre)
        self.setWindowTitle("Traductor: términos de uso")
        self.resize(760, 680)
        letra = QFont(self.font())
        letra.setPointSize(12)
        self.setFont(letra)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(16, 16, 16, 16)
        caja.setSpacing(12)
        caja.addWidget(visor(TERMINOS), 1)
        fila = QHBoxLayout()
        if pedir:
            casilla = QCheckBox("He leído y acepto los términos de uso")
            salir, aceptar = QPushButton("Salir"), QPushButton("Aceptar y continuar")
            aceptar.setEnabled(False)
            casilla.toggled.connect(aceptar.setEnabled)
            salir.clicked.connect(self.reject)
            aceptar.clicked.connect(self.accept)
            elementos = (casilla, None, salir, aceptar)
        else:
            cerrar = QPushButton("Cerrar")
            cerrar.clicked.connect(self.accept)
            elementos = (None, cerrar)
        for elemento in elementos:
            fila.addWidget(elemento) if elemento else fila.addStretch()
        caja.addLayout(fila)


class PestanaSoniox(QWidget):
    """Claves, gasto y saldo. Las consultas van en otro hilo para no bloquear."""

    respuesta = Signal(str, object)

    def __init__(self, ventana: "Ventana", formulario: QFormLayout):
        super().__init__()
        self.ventana = ventana
        self.respuesta.connect(self._mostrar)

        self.clave = self._campo("Pega aquí la clave de API")
        self.estado_clave = self._texto()
        formulario.addRow("Clave de Soniox", self._con_botones(
            self.clave, ("Guardar", self._guardar_clave)))
        formulario.addRow("", self.estado_clave)
        formulario.addRow("", self._enlace("Crear una clave en Soniox", cuenta.URL_CLAVES))

        self.saldo = self._texto()
        formulario.addRow("Crédito disponible", self.saldo)
        formulario.addRow("", self._con_botones(
            QWidget(), ("Recargar crédito", lambda: abrir(cuenta.URL_RECARGA)),
            ("Actualizar", self.actualizar)))
        self.gasto = self._texto()
        formulario.addRow("Gasto real", self.gasto)

        self.organizacion = self._campo("Opcional: empieza por snx_org_")
        self.estado_organizacion = self._texto()
        formulario.addRow("Clave de organización", self._con_botones(
            self.organizacion, ("Guardar", self._guardar_organizacion)))
        formulario.addRow("", self.estado_organizacion)

        nota = self._texto(
            "Soniox solo enseña el crédito con una clave de organización. Se crea en su consola, "
            "en Settings → Organization API keys. Da acceso a datos de toda la cuenta: si te deja "
            "elegir permisos, marca solo los de lectura.\n\n"
            "Las claves se guardan en este ordenador, en un archivo que solo puede leer tu usuario.")
        caja = QVBoxLayout(self)
        caja.setContentsMargins(20, 18, 20, 14)
        caja.setSpacing(16)
        caja.addLayout(formulario)
        caja.addWidget(nota)
        caja.addStretch()
        self.actualizar()

    # --- Piezas ----------------------------------------------------------
    @staticmethod
    def _campo(ayuda: str) -> QLineEdit:
        campo = QLineEdit(placeholderText=ayuda)
        campo.setEchoMode(QLineEdit.Password)
        return campo

    @staticmethod
    def _texto(texto: str = "") -> QLabel:
        etiqueta = QLabel(texto)
        etiqueta.setWordWrap(True)
        etiqueta.setTextFormat(Qt.PlainText)
        return etiqueta

    @staticmethod
    def _enlace(texto: str, url: str) -> QLabel:
        etiqueta = QLabel(f'<a href="{url}">{texto}</a>')
        etiqueta.linkActivated.connect(abrir)
        return etiqueta

    @staticmethod
    def _con_botones(principal: QWidget, *botones) -> QWidget:
        fila = QWidget()
        caja = QHBoxLayout(fila)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.addWidget(principal, 1)
        for texto, accion in botones:
            boton = QPushButton(texto)
            boton.setAutoDefault(False)
            boton.clicked.connect(lambda _=False, a=accion: a())
            caja.addWidget(boton)
        return fila

    # --- Consultas -------------------------------------------------------
    def _consultar(self, asunto: str, funcion, *datos) -> None:
        def trabajar() -> None:
            try:
                resultado = funcion(*datos)
            except cuenta.ErrorCuenta as error:
                resultado = error
            except (KeyError, TypeError, ValueError):
                resultado = cuenta.ErrorCuenta("Soniox respondió algo inesperado.")
            try:
                self.respuesta.emit(asunto, resultado)
            except RuntimeError:
                pass  # La ventana de ajustes ya se cerró.

        threading.Thread(target=trabajar, daemon=True).start()

    def actualizar(self) -> None:
        try:
            clave = leer_clave()
            self.estado_clave.setText("Hay una clave guardada.")
            self.gasto.setText("Consultando…")
            self._consultar("gasto", cuenta.consultar_gasto, clave)
        except FaltaClave:
            self.estado_clave.setText("Sin clave: el traductor no puede funcionar.")
            self.gasto.setText("—")
        if organizacion := leer_clave_organizacion():
            self.estado_organizacion.setText("Hay una clave guardada.")
            self.saldo.setText("Consultando…")
            self._consultar("saldo", cuenta.consultar_saldo, organizacion)
        else:
            self.estado_organizacion.setText("")
            self.saldo.setText("Necesita la clave de organización (abajo)")

    def _guardar_clave(self) -> None:
        self._nueva = self.clave.text().strip()
        if self._nueva:
            self.estado_clave.setText("Comprobando…")
            self._consultar("clave", cuenta.comprobar_clave, self._nueva)

    def _guardar_organizacion(self) -> None:
        self._nueva_org = self.organizacion.text().strip()
        if not self._nueva_org:  # Vacío: se quita la guardada.
            guardar_clave("organizacion", "")
            return self.actualizar()
        self.estado_organizacion.setText("Comprobando…")
        self._consultar("organizacion", cuenta.consultar_saldo, self._nueva_org)

    def _mostrar(self, asunto: str, dato) -> None:
        fallo = isinstance(dato, cuenta.ErrorCuenta)
        if asunto == "clave":
            if fallo:
                return self.estado_clave.setText(f"No se ha guardado. {dato}")
            guardar_clave("proyecto", self._nueva)
            self.clave.clear()
            self.actualizar()
            self.estado_clave.setText("Clave correcta y guardada.")
            self.ventana.reiniciar()
        elif asunto == "organizacion":
            if fallo:
                return self.estado_organizacion.setText(f"No se ha guardado. {dato}")
            guardar_clave("organizacion", self._nueva_org)
            self.ventana.vigilar_saldo()
            self.organizacion.clear()
            self.estado_organizacion.setText("Clave correcta y guardada.")
            self._mostrar("saldo", dato)
        elif asunto == "gasto":
            if fallo:
                horas = consumo()
                self.gasto.setText(f"{dato} Estimación: hoy {coste(horas['hoy']):.2f} $, "
                                   f"este mes {coste(horas['mes']):.2f} $")
            else:
                self.gasto.setText(f"Hoy {dato.hoy:.2f} $ · Este mes {dato.mes:.2f} $")
        elif fallo:
            self.saldo.setText(str(dato))
        else:
            texto = f"{dato.disponible:.2f} $ (unas {dato.disponible / PRECIO_HORA:.0f} h)"
            if dato.agotado:
                texto = f"Agotado ({dato.disponible:.2f} $)"
            self.saldo.setText(texto + (" · recarga automática" if dato.recarga_automatica else ""))


def abrir(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


class Ventana(QWidget):
    def __init__(self, config: Config, salida: str | None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.config, self.salida = config, salida
        self.motor: Motor | Llamada | None = None
        self.estados: dict[str, tuple[str, str]] = {}  # Último estado de cada sentido.
        self.hilo: threading.Thread | None = None
        self.cerrando = self.reinicio = False
        self.ultimo = time.monotonic()
        self.setWindowTitle("Traductor")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMinimumSize(360, 90)

        self.texto = Texto(config)
        self.punto = QLabel("●")
        self.detalle = QLabel()
        self.boton = self._boton("", "Iniciar o parar", self.alternar)
        self.boton_voz = self._boton("Voz", "Leer la traducción en voz alta", self.alternar_voz)
        self.boton_voz.setCheckable(True)
        self.boton_llamada = self._boton(
            "Llamada", "Traducir una llamada en los dos sentidos (experimental).\n"
            "Usa tu micrófono: los demás te oyen en inglés con una voz sintética.\n"
            "Ponte auriculares, avisa a los demás y pide permiso.", self.alternar_llamada)
        self.boton_llamada.setCheckable(True)
        self.boton_micro = self._boton(
            "Silenciar", "Dejar de enviar tu voz", self.alternar_micro)
        self.boton_micro.setObjectName("micro")
        self.boton_micro.setCheckable(True)
        self.boton_micro.hide()
        self.boton_guardar = self._boton(
            "Guardar", "Guardar la conversación en un archivo de texto.\n"
            "En una llamada, avisa a los demás y pide permiso.", self.alternar_guardado)
        self.boton_guardar.setObjectName("guardar")
        self.boton_guardar.setCheckable(True)
        self.conversacion: Conversacion | None = None
        barra = QHBoxLayout()
        barra.setContentsMargins(0, 0, 0, 0)
        for elemento in (self.punto, self.detalle):
            barra.addWidget(elemento)
        barra.addStretch()
        for elemento in (self.boton, self.boton_voz, self.boton_llamada, self.boton_micro, self.boton_guardar,
                         self._boton("Ajustes", "Letra, voz, volumen y consumo", self.ajustes),
                         self._boton("✕", "Cerrar", self.close)):
            barra.addWidget(elemento)
        self.asa = QSizeGrip(self)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(14, 6, 14, 10)
        caja.addLayout(barra)
        self.aviso_saldo = QLabel()
        self.aviso_saldo.setObjectName("avisoSaldo")
        self.aviso_saldo.setAlignment(Qt.AlignCenter)
        self.aviso_saldo.linkActivated.connect(abrir)
        self.aviso_saldo.hide()
        caja.addWidget(self.aviso_saldo)
        caja.addWidget(self.texto, 1)
        self.dicho = QLabel()  # Lo que la otra persona oye de ti.
        self.dicho.setObjectName("dicho")
        self.dicho.setTextFormat(Qt.PlainText)
        self.dicho.setWordWrap(True)
        self.dicho.hide()
        caja.addWidget(self.dicho)
        self.setStyleSheet(
            "Ventana > QLabel { color: #bdc1c6; font-size: 11px; }"
            "Ventana > QLabel#avisoSaldo { color: #202124; background: #fdd663;"
            " border-radius: 5px; padding: 4px 8px; font-size: 13px; font-weight: 600; }"
            "Ventana QToolButton { color: #e8eaed; background: rgba(255,255,255,28);"
            " border: none; border-radius: 5px; padding: 3px 9px; font-size: 12px; }"
            "Ventana QToolButton:hover { background: rgba(255,255,255,60); }"
            "Ventana QToolButton:checked { background: #1a73e8; }"
            "Ventana > QLabel#dicho { color: #a8c7fa; font-size: 13px; }"
            "Ventana QToolButton#micro:checked { background: #b06000; }"
            "Ventana QToolButton#guardar:checked { background: #c5221f; }")

        self.puente = Puente()
        self.puente.subtitulo.connect(self._subtitulo)
        self.puente.estado.connect(self._estado)
        self.puente.fin.connect(self._fin)
        self.puente.saldo.connect(self._saldo)
        self.puente.sin_guardar.connect(self._sin_guardar)
        self.vigia = QTimer(self, interval=60_000)
        self.vigia.timeout.connect(self.vigilar_saldo)
        self.vigia.start()
        self.guardado = QTimer(self, singleShot=True, interval=500)
        self.guardado.timeout.connect(self._guardar)
        self.reloj = QTimer(self, interval=500)
        self.reloj.timeout.connect(self._tic)
        self.reloj.start()
        self._colocar()
        self._mostrar_estado("parado", "Parado")

    def _boton(self, texto: str, ayuda: str, accion) -> QToolButton:
        boton = QToolButton(text=texto, toolTip=ayuda)
        boton.setFocusPolicy(Qt.NoFocus)
        boton.clicked.connect(lambda: accion())
        return boton

    def _colocar(self) -> None:
        if self.config.geometria:
            rect = QRect(*self.config.geometria)
            # Se ignora si ese monitor ya no está conectado.
            if any(p.availableGeometry().intersects(rect) for p in QApplication.screens()):
                return self.setGeometry(rect)
        zona = QApplication.primaryScreen().availableGeometry()
        ancho, alto = min(900, zona.width() - 80), 150
        self.setGeometry(zona.center().x() - ancho // 2, zona.bottom() - alto - 60, ancho, alto)

    # --- Motor -----------------------------------------------------------
    @property
    def activo(self) -> bool:
        return self.hilo is not None

    def alternar(self) -> None:
        self.parar() if self.activo else self.iniciar()

    def iniciar(self) -> None:
        self.texto.vaciar()
        self.estados.clear()
        self.dicho.clear()
        self.boton_micro.setChecked(False)
        self._marcar_micro()
        if self.boton_llamada.isChecked():
            self.motor = motor = Llamada(
                self.config, self.puente.subtitulo.emit, self.puente.estado.emit, self.salida)
            motor.al_hablar = self._anotar
        else:
            self.motor = motor = Motor(
                self.config, lambda sub: self.puente.subtitulo.emit(OTRO, sub),
                lambda estado, detalle: self.puente.estado.emit(OTRO, estado, detalle), self.salida)
            motor.al_hablar = lambda bloque: self._anotar("Audio", bloque)
        if self.boton_guardar.isChecked():
            self._empezar_a_guardar()

        def trabajar() -> None:
            error = None
            try:
                asyncio.run(motor.ejecutar())
            except Exception as fallo:
                error = fallo
            self.puente.fin.emit(error)

        self.hilo = threading.Thread(target=trabajar, daemon=True)
        self.hilo.start()
        self._mostrar_estado("esperando", "Iniciando")
        self.avisar_saldo("")
        self.vigilar_saldo()

    def parar(self) -> None:
        if self.motor:
            self.boton.setEnabled(False)
            self.detalle.setText("Parando")
            self.motor.detener()

    def reiniciar(self) -> None:
        """Empieza a usar una clave nueva, también si ya estaba traduciendo."""
        self.reinicio = self.activo
        self.parar() if self.activo else self.iniciar()

    def _fin(self, error: Exception | None) -> None:
        if self.hilo:
            self.hilo.join()
        self.hilo = self.motor = None
        self._dejar_de_guardar()
        self.dicho.hide()
        self.boton_micro.hide()
        self.boton.setEnabled(True)
        if self.cerrando:
            return QApplication.quit()
        if self.reinicio:
            self.reinicio = False
            return self.iniciar()
        self._mostrar_estado("error" if error else "parado", "Error" if error else "Parado")
        if isinstance(error, ErrorSoniox) and error.codigo == 402:
            self.texto.vaciar()
            self.avisar_saldo("Sin saldo en Soniox, o límite de gasto alcanzado.")
        else:
            self.texto.avisar(str(error or ""))

    # --- Llamada ---------------------------------------------------------
    # Tampoco se recuerda al cerrar: el micrófono solo se usa si se pide cada vez.
    def alternar_llamada(self) -> None:
        if self.boton_llamada.isChecked():
            self.config.con_voz = True
        self.reiniciar()

    def alternar_micro(self) -> None:
        if isinstance(self.motor, Llamada):
            self.motor.silenciar(self.boton_micro.isChecked())
        self._marcar_micro()

    def _marcar_micro(self) -> None:
        self.boton_micro.setText("Silenciado" if self.boton_micro.isChecked() else "Silenciar")

    # --- Conversación ----------------------------------------------------
    # El botón no se recuerda al cerrar: guardar es siempre una decisión consciente.
    def alternar_guardado(self) -> None:
        guardar = self.boton_guardar.isChecked()
        self._marcar_guardado(guardar)
        if not guardar:
            self._dejar_de_guardar()
        elif self.activo:
            self._empezar_a_guardar()

    def _marcar_guardado(self, guardar: bool) -> None:
        self.boton_guardar.setChecked(guardar)
        self.boton_guardar.setText("Guardando" if guardar and self.activo else "Guardar")

    def _empezar_a_guardar(self) -> None:
        self.conversacion = Conversacion(
            llamada=isinstance(self.motor, Llamada), al_fallar=self.puente.sin_guardar.emit)

    def _dejar_de_guardar(self) -> None:
        conversacion, self.conversacion = self.conversacion, None
        if conversacion:
            conversacion.cerrar()

    def _anotar(self, quien: str, bloque: Bloque) -> None:  # Llega desde el hilo del motor.
        if conversacion := self.conversacion:
            conversacion.anotar(quien, bloque)

    def _sin_guardar(self, mensaje: str) -> None:
        self.conversacion = None
        self._marcar_guardado(False)
        self.texto.avisar(mensaje)
        self.ultimo = time.monotonic()

    def abrir_conversaciones(self) -> None:
        try:
            carpeta = preparar_carpeta(carpeta_conversaciones())
        except OSError as error:
            return self.texto.avisar(f"No se pudo abrir la carpeta: {error.strerror}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(carpeta)))

    # --- Saldo -----------------------------------------------------------
    def vigilar_saldo(self) -> None:
        """Solo es posible con la clave de organización."""
        clave = leer_clave_organizacion()
        if not (self.activo and clave):
            return

        def trabajar() -> None:
            try:
                self.puente.saldo.emit(cuenta.consultar_saldo(clave))
            except (cuenta.ErrorCuenta, KeyError, TypeError, ValueError, RuntimeError):
                pass  # Un fallo pasajero no debe molestar: se repite en un minuto.

        threading.Thread(target=trabajar, daemon=True).start()

    def _saldo(self, saldo: "cuenta.Saldo") -> None:
        if not self.motor or saldo.recarga_automatica:
            return
        minutos = minutos_restantes(saldo.disponible, self.motor.segundos_en_curso())
        if isinstance(self.motor, Llamada):
            minutos /= 2  # Dos conexiones: gasta hasta el doble.
        if saldo.agotado or minutos < 1:
            self.avisar_saldo("Tu saldo de Soniox está a punto de agotarse.")
        elif minutos <= MINUTOS_AVISO:
            self.avisar_saldo(f"Te quedan unos {minutos:.0f} min antes de agotar tu saldo.")
        else:
            self.avisar_saldo("")

    def avisar_saldo(self, mensaje: str) -> None:
        self.aviso_saldo.setText(
            f'{mensaje} <a href="{cuenta.URL_RECARGA}" style="color:#174ea6">Recargar</a>')
        self.aviso_saldo.setVisible(bool(mensaje))

    def _subtitulo(self, quien: str, sub: Subtitulo) -> None:
        if quien == YO:
            if sub.terminado:
                self.dicho.setText(f"Tú: {sub.firme}")
                self.dicho.show()
            return
        self.ultimo = time.monotonic()
        self.texto.poner(sub)

    def _estado(self, quien: str, estado: str, detalle: str) -> None:
        if estado == "preparando":
            return self._mostrar_estado("esperando", detalle)
        if estado == "listo":
            self.boton_micro.show()
            return
        if estado == "aviso":
            self.boton_voz.setChecked(self.config.con_voz)
            self.texto.avisar(detalle)
            self.ultimo = time.monotonic()
        else:
            # El punto está verde si se envía audio en cualquiera de los dos sentidos.
            self.estados[quien] = (estado, detalle)
            actuales = sorted(self.estados.values(), key=lambda e: PRIORIDAD.index(e[0]))
            self._mostrar_estado(*actuales[0])

    def _mostrar_estado(self, estado: str, detalle: str) -> None:
        self.punto.setStyleSheet(f"color: {COLORES[estado]};")
        self.detalle.setText(detalle if len(detalle) < 60 else detalle[:57] + "...")
        self.detalle.setToolTip(detalle)
        self.boton.setText("Parar" if self.activo else "Iniciar")
        self._marcar_guardado(self.boton_guardar.isChecked())
        self.boton_voz.setChecked(self.config.con_voz)

    def _tic(self) -> None:
        if self.activo and time.monotonic() - self.ultimo > SEGUNDOS_VISIBLE:
            self.texto.vaciar()

    # --- Ajustes ---------------------------------------------------------
    def alternar_voz(self) -> None:
        self.config.con_voz = self.boton_voz.isChecked()
        self.config_cambiada(True)

    def ajustes(self, en_soniox: bool = False) -> None:
        dialogo = Ajustes(self, en_soniox)
        dialogo.setAttribute(Qt.WA_DeleteOnClose)
        dialogo.open()

    def config_cambiada(self, audio: bool) -> None:
        self.update()
        self.texto.update()
        self.audio_pendiente = getattr(self, "audio_pendiente", False) or audio
        self.guardado.start()

    def _guardar(self) -> None:
        if self.isVisible():
            self.config.geometria = list(self.geometry().getRect())
        self.config.guardar()
        if getattr(self, "audio_pendiente", False) and self.motor:
            self.motor.aplicar_config()
        self.audio_pendiente = False

    # --- Ventana ---------------------------------------------------------
    def paintEvent(self, _evento) -> None:
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.Antialiasing)
        pintor.setPen(Qt.NoPen)
        # Nunca del todo transparente: si no, no se podría arrastrar.
        pintor.setBrush(QColor(16, 17, 20, max(3, round(self.config.opacidad * 2.55))))
        pintor.drawRoundedRect(self.rect(), 12, 12)

    def mousePressEvent(self, evento) -> None:
        if evento.button() == Qt.LeftButton:
            self.windowHandle().startSystemMove()

    def moveEvent(self, _evento) -> None:
        self.guardado.start()

    def resizeEvent(self, _evento) -> None:
        self.asa.move(self.width() - self.asa.width(), self.height() - self.asa.height())
        self.guardado.start()

    def closeEvent(self, evento) -> None:
        self._guardar()
        if self.activo:
            evento.ignore()
            self.cerrando = True
            self.parar()
        else:
            QApplication.quit()


def _preparar_qt() -> None:
    # En Wayland, GNOME no deja que una ventana se mantenga encima; en XWayland sí.
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    local = RAIZ / ".venv/lib-extra/libxcb-cursor.so.0"
    if local.exists():
        ctypes.CDLL(str(local), mode=ctypes.RTLD_GLOBAL)


def ejecutar(config: Config, salida: str | None, guardar: bool = False) -> int:
    _preparar_qt()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("traductor")
    app.setDesktopFileName("traductor")
    app.setWindowIcon(QIcon(str(RAIZ / "recursos/traductor.svg")))
    app.setQuitOnLastWindowClosed(False)
    cerrojo = QLockFile(
        QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation) + "/traductor.lock")
    if not cerrojo.tryLock(100):
        QMessageBox.information(None, "Traductor", "El traductor ya está abierto.")
        return 1
    # Sin aceptar no se crea ni la ventana: no se captura ni se envía nada.
    if not config.terminos_al_dia:
        if Terminos().exec() != QDialog.Accepted:
            return 0
        config.aceptar_terminos()
    ventana = Ventana(config, salida)
    ventana._marcar_guardado(guardar)
    for senal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(senal, lambda *_: ventana.close())
    ventana.show()
    try:
        leer_clave()
        ventana.iniciar()
    except FaltaClave as error:
        ventana.texto.avisar(str(error))
        QTimer.singleShot(0, lambda: ventana.ajustes(en_soniox=True))
    return app.exec()
