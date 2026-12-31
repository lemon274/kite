"""Kite's window on Windows. It draws the same files as on Linux, and does for
them what window/main.cpp does there."""

import json
import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QJSValue, QQmlApplicationEngine, qjsEngine
from PySide6.QtQuick import QQuickWindow

from kite.common import Paths

from . import api, start
from .words import qml_folder

HERE = Path(__file__).resolve().parent


class Kite(QObject):
    stateChanged, accentChanged, zoomChanged = Signal(), Signal(), Signal()

    def __init__(self):
        super().__init__()
        self.paths = Paths()
        self._state, self.waiting, self.count, self.tries = {}, {}, 0, 0
        self.size_file = self.paths.config / "text-size"
        try:
            self.size = min(200, max(60, int(self.size_file.read_text())))
        except (OSError, ValueError):
            self.size = 100
        self.again = QTimer(self, singleShot=True)
        self.again.timeout.connect(self.open)
        self.line = QLocalSocket(self)
        self.line.connected.connect(self.there)
        self.line.readyRead.connect(self.read)
        self.line.disconnected.connect(self.lost)
        self.line.errorOccurred.connect(self.lost)

    def open(self):
        if file := os.environ.get("KITE_WINDOW_STATE"):       # pictures of the window are made with a state from a file
            self._state = json.loads(Path(file).read_text(encoding="utf-8"))
            return self.stateChanged.emit()
        self.line.connectToServer(self.paths.control)

    def there(self):
        self.tries = 60                  # whoever stops it now means it
        self.send({"do": "watch", "window": True})

    def close(self):
        """Before the window goes: nothing may call into it after that."""
        self.again.stop()
        self.waiting.clear()
        self.line.blockSignals(True)
        self.line.abort()

    state = Property("QVariantMap", lambda self: self._state, notify=stateChanged)
    ready = Property(bool, lambda self: bool(self._state), notify=stateChanged)
    accent = Property(str, lambda self: "", notify=accentChanged)
    shade = Property(str, lambda self: "", notify=accentChanged)      # Qt knows whether Windows is light or dark
    zoom = Property(float, lambda self: self.size / 100, notify=zoomChanged)

    @Slot("QVariantMap")
    @Slot("QVariantMap", QJSValue)
    def ask(self, wish, then=None):
        """`then` is called with (value, error, detail)."""
        wish = {key: value.toVariant() if isinstance(value, QJSValue) else value for key, value in wish.items()}
        if wish.get("key") == "network":
            api.to_front()               # Windows may ask something before it lets other devices in
        self.count += 1
        if then is not None and then.isCallable():
            self.waiting[self.count] = then
        self.send({**wish, "id": self.count})

    @Slot(str)
    def copy(self, text):
        QGuiApplication.clipboard().setText(text)

    @Slot(str)
    def openOutside(self, what):
        if re.match(r"https?://", what) or Path(what).is_dir():
            os.startfile(what)

    @Slot(int)
    def larger(self, steps):
        self.size = min(200, max(60, self.size + steps * 10)) if steps else 100
        self.size_file.parent.mkdir(parents=True, exist_ok=True)
        self.size_file.write_text(str(self.size))
        self.zoomChanged.emit()

    def send(self, line):
        if self.line.state() == QLocalSocket.LocalSocketState.ConnectedState:
            self.line.write(json.dumps(line).encode() + b"\n")

    def read(self):
        while self.line.canReadLine():
            try:
                line = json.loads(bytes(self.line.readLine()))
            except ValueError:
                continue
            if "state" in line:
                self._state = line["state"]
                self.stateChanged.emit()
                if (self._state.get("kite_newer") or {}).get("step") == "installing":     # Windows can't replace what is open
                    QTimer.singleShot(1500, QGuiApplication.quit)
            elif then := self.waiting.pop(line.get("reply"), None):
                engine = qjsEngine(self)
                then.call([engine.toScriptValue(line.get("value")), QJSValue(line.get("error", "")), QJSValue(line.get("detail", ""))])

    def lost(self, *_):
        self.waiting.clear()
        if self._state:
            self._state = {}
            self.stateChanged.emit()
        # More than once, as the service of a window that was just closed may still be leaving.
        if self.tries % 10 == 0 and self.tries < 60 and not os.environ.get("KITE_ROOT"):
            start("background")
        self.tries += 1
        self.again.start(300)


def text_scale():
    """How large Windows shows text, under Accessibility. Qt sees to the screen's own scale."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as key:
            return min(2.25, max(1, winreg.QueryValueEx(key, "TextScaleFactor")[0] / 100))
    except OSError:
        return 1


def already_open(path):
    """A second launch brings the window that is already open to the front."""
    line = QLocalSocket()
    line.connectToServer(path)
    if not line.waitForConnected(200):
        return False
    api.to_front()
    line.write(b"\n")
    line.waitForBytesWritten(300)
    return True


def run(arguments=()):
    picture = os.environ.get("OMARCHY_LOOK_SCREENSHOT", "")
    # The card's memory is for the models: the processor draws this window.
    os.environ.setdefault("QSG_RHI_PREFER_SOFTWARE_RENDERER", "1")
    os.environ.setdefault("QT_SCALE_FACTOR", str(text_scale()))
    paths = Paths()
    app = QGuiApplication(["kite", *arguments])
    if not picture and already_open(paths.window):
        return 0
    api.named()
    app.setApplicationName("kite")
    app.setApplicationDisplayName("Kite")
    app.setWindowIcon(QIcon(str(HERE / "kite.ico")))
    app.styleHints().setUseHoverEffects(True)
    qml = qml_folder()
    QFontDatabase.addApplicationFont(str(qml.parent.parent / "share/Inter.ttf"))
    font = QFont("Inter")
    font.setPixelSize(14)
    app.setFont(font)
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)

    kite, engine = Kite(), QQmlApplicationEngine()
    engine.rootContext().setContextProperty("kite", kite)
    engine.load(QUrl.fromLocalFile(str(qml / "Main.qml")))
    if not engine.rootObjects():
        return 1
    window = engine.rootObjects()[0]
    kite.open()
    server = QLocalServer()
    if not picture:
        def called():
            line = server.nextPendingConnection()
            line.disconnected.connect(line.deleteLater)
            window.show()
            window.raise_()
            window.requestActivate()
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        server.newConnection.connect(called)
        server.listen(paths.window)
    else:
        take_picture(app, window, picture)
    code = app.exec()
    kite.close()
    del engine
    return code


def take_picture(app, window, file):
    """Draws the window into a file and ends, for looking at it without a screen."""
    size = os.environ.get("OMARCHY_LOOK_SIZE", "").split("x")
    if len(size) == 2:
        window.resize(int(size[0]), int(size[1]))
    if page := os.environ.get("KITE_WINDOW_PAGE"):
        window.setProperty("open", page)
    if down := float(os.environ.get("KITE_WINDOW_DOWN") or 0):
        QTimer.singleShot(700, lambda: window.setProperty("scrolled", down))
    QTimer.singleShot(1500, lambda: (window.grabWindow().save(file), app.quit()))


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
