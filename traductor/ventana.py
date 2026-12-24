"""Ventana flotante de subtítulos."""

import asyncio
import ctypes
import os
import signal
import sys
import threading
import time

from PySide6.QtCore import QLockFile, QObject, QPointF, QRect, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QMessageBox, QSizeGrip, QSizePolicy, QSlider, QSpinBox, QToolButton,
    QVBoxLayout, QWidget,
)

from .config import RAIZ, VOCES, Config, FaltaClave, consumo, coste, leer_clave
from .motor import Motor
from .soniox import Subtitulo

SEGUNDOS_VISIBLE = 8  # Tras este silencio se borra el último subtítulo.
COLORES = {
    "parado": "#9aa0a6", "esperando": "#8ab4f8", "traduciendo": "#81c995",
    "pausa": "#8ab4f8", "reconectando": "#fdd663", "error": "#f28b82",
}


class Puente(QObject):
    """Lleva los avisos del hilo del motor al de la ventana."""

    subtitulo = Signal(object)
    estado = Signal(str, str)
    fin = Signal(str)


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
    def __init__(self, ventana: "Ventana"):
        super().__init__(ventana)
        self.ventana, c = ventana, ventana.config
        self.setWindowTitle("Ajustes del traductor")
        self.setMinimumWidth(620)
        self.setStyleSheet("Ajustes QWidget { font-size: 13pt; }")
        formulario = QFormLayout()
        formulario.setVerticalSpacing(14)
        formulario.setHorizontalSpacing(20)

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
        formulario.addRow("Velocidad de la voz", self._barra("velocidad_voz", 60, 150))
        acelerar = QCheckBox("Acelerar un poco cuando se retrasa")
        acelerar.setChecked(c.acelerar_voz)
        acelerar.toggled.connect(lambda v: self._poner("acelerar_voz", v))
        formulario.addRow("", acelerar)
        formulario.addRow("Volumen de la voz", self._barra("volumen_voz", 10, 100, True))
        formulario.addRow("Volumen del original", self._barra("volumen_original", 0, 100, True))
        formulario.addRow("Pausar tras silencio (s)", self._numero("pausa", 5, 600))

        gasto = consumo()
        etiqueta = QLabel("\n".join(
            f"{nombre}: {gasto[clave] / 60:.0f} min · {coste(gasto[clave]):.2f} $"
            for nombre, clave in (("Hoy", "hoy"), ("Este mes", "mes"), ("Total", "total"))))
        # Sin alto fijo, la nota de abajo le quita sitio y se corta.
        etiqueta.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        formulario.addRow("Consumo aproximado", etiqueta)

        nota = QLabel("El original solo se baja con la voz activada. La primera vez que "
                      "eliges una voz nueva se descarga (60-110 MB).")
        nota.setWordWrap(True)
        botones = QDialogButtonBox(QDialogButtonBox.Close)
        botones.button(QDialogButtonBox.Close).setText("Cerrar")
        botones.rejected.connect(self.accept)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(24, 20, 24, 20)
        caja.setSpacing(16)
        caja.addLayout(formulario)
        caja.addWidget(nota)
        caja.addWidget(botones)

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


class Ventana(QWidget):
    def __init__(self, config: Config, salida: str | None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.config, self.salida = config, salida
        self.motor: Motor | None = None
        self.hilo: threading.Thread | None = None
        self.cerrando = False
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
        barra = QHBoxLayout()
        barra.setContentsMargins(0, 0, 0, 0)
        for elemento in (self.punto, self.detalle):
            barra.addWidget(elemento)
        barra.addStretch()
        for elemento in (self.boton, self.boton_voz,
                         self._boton("Ajustes", "Letra, voz, volumen y consumo", self.ajustes),
                         self._boton("✕", "Cerrar", self.close)):
            barra.addWidget(elemento)
        self.asa = QSizeGrip(self)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(14, 6, 14, 10)
        caja.addLayout(barra)
        caja.addWidget(self.texto, 1)
        self.setStyleSheet(
            "Ventana > QLabel { color: #bdc1c6; font-size: 11px; }"
            "Ventana QToolButton { color: #e8eaed; background: rgba(255,255,255,28);"
            " border: none; border-radius: 5px; padding: 3px 9px; font-size: 12px; }"
            "Ventana QToolButton:hover { background: rgba(255,255,255,60); }"
            "Ventana QToolButton:checked { background: #1a73e8; }")

        self.puente = Puente()
        self.puente.subtitulo.connect(self._subtitulo)
        self.puente.estado.connect(self._estado)
        self.puente.fin.connect(self._fin)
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
        self.motor = motor = Motor(
            self.config, self.puente.subtitulo.emit, self.puente.estado.emit, self.salida)

        def trabajar() -> None:
            error = ""
            try:
                asyncio.run(motor.ejecutar())
            except FaltaClave as fallo:
                error = str(fallo)
            except Exception as fallo:
                error = f"{fallo}"
            self.puente.fin.emit(error)

        self.hilo = threading.Thread(target=trabajar, daemon=True)
        self.hilo.start()
        self._mostrar_estado("esperando", "Iniciando")

    def parar(self) -> None:
        if self.motor:
            self.boton.setEnabled(False)
            self.detalle.setText("Parando")
            self.motor.detener()

    def _fin(self, error: str) -> None:
        if self.hilo:
            self.hilo.join()
        self.hilo = self.motor = None
        self.boton.setEnabled(True)
        if self.cerrando:
            return QApplication.quit()
        self._mostrar_estado("error" if error else "parado", "Error" if error else "Parado")
        self.texto.avisar(error)

    def _subtitulo(self, sub: Subtitulo) -> None:
        self.ultimo = time.monotonic()
        self.texto.poner(sub)

    def _estado(self, estado: str, detalle: str) -> None:
        if estado == "aviso":
            self.boton_voz.setChecked(self.config.con_voz)
            self.texto.avisar(detalle)
            self.ultimo = time.monotonic()
        else:
            self._mostrar_estado(estado, detalle)

    def _mostrar_estado(self, estado: str, detalle: str) -> None:
        self.punto.setStyleSheet(f"color: {COLORES[estado]};")
        self.detalle.setText(detalle if len(detalle) < 60 else detalle[:57] + "...")
        self.detalle.setToolTip(detalle)
        self.boton.setText("Parar" if self.activo else "Iniciar")
        self.boton_voz.setChecked(self.config.con_voz)

    def _tic(self) -> None:
        if self.activo and time.monotonic() - self.ultimo > SEGUNDOS_VISIBLE:
            self.texto.vaciar()

    # --- Ajustes ---------------------------------------------------------
    def alternar_voz(self) -> None:
        self.config.con_voz = self.boton_voz.isChecked()
        self.config_cambiada(True)

    def ajustes(self) -> None:
        dialogo = Ajustes(self)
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


def ejecutar(config: Config, salida: str | None) -> int:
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
    ventana = Ventana(config, salida)
    for senal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(senal, lambda *_: ventana.close())
    ventana.show()
    try:
        leer_clave()
        ventana.iniciar()
    except FaltaClave as error:
        ventana.texto.avisar(str(error))
    return app.exec()
