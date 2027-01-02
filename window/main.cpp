// Kite's window. This program only opens it, keeps the line to the service, and
// hands what comes over it to the QML files beside it. Those are read when the
// window opens, so changing one needs no compiler.

#include <QClipboard>
#include <QColor>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusVariant>
#include <QDir>
#include <QFile>
#include <QFileSystemWatcher>
#include <QFontDatabase>
#include <QGuiApplication>
#include <QIcon>
#include <QJSValue>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QLocalSocket>
#include <QProcess>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QRegularExpression>
#include <QStandardPaths>
#include <QStyleHints>
#include <QTimer>
#include <sys/resource.h>
#include <unistd.h>

namespace {

QStringList ownSettings; // of the environment, for drawing without the graphics card

void put(const char *name, const QByteArray &value) {
    qputenv(name, value);
    ownSettings << name;
}

// The card's memory is for the models: the processor draws this window.
void drawWithoutCard() {
    if (qEnvironmentVariable("QT_QPA_PLATFORM") == "offscreen" || !QFile::exists("/proc/driver/nvidia/version"))
        return;
    const QByteArray mesa = "/usr/share/glvnd/egl_vendor.d/50_mesa.json";
    if (QFile::exists(mesa)) {
        put("__EGL_VENDOR_LIBRARY_FILENAMES", mesa);
        put("__GLX_VENDOR_LIBRARY_NAME", "mesa");
        put("LIBGL_ALWAYS_SOFTWARE", "1");
        put("QSG_RHI_BACKEND", "opengl");
    } else {
        put("QT_QUICK_BACKEND", "software");
    }
}

// How large the desktop shows text. Asked over a connection of its own, since
// the desktop ties an app's name to the first one.
double desktopScale() {
    QDBusMessage ask = QDBusMessage::createMethodCall("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Settings", "ReadOne");
    ask.setArguments({"org.gnome.desktop.interface", "text-scaling-factor"});
    ask.setAutoStartService(false);
    const QDBusMessage answer = QDBusConnection::connectToBus(QDBusConnection::SessionBus, "kite-text-size").call(ask, QDBus::Block, 300);
    QDBusConnection::disconnectFromBus("kite-text-size");
    const double scale = answer.type() == QDBusMessage::ReplyMessage && !answer.arguments().isEmpty() ? answer.arguments().first().value<QDBusVariant>().variant().toDouble() : 1;
    return scale > 0.4 && scale < 4 ? scale : 1;
}

QString runtime() {
    const QString root = qEnvironmentVariable("KITE_ROOT");
    return root.isEmpty() ? QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation) + "/kite" : root + "/run";
}

} // namespace

class Kite : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap state READ state NOTIFY stateChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY stateChanged)
    Q_PROPERTY(QString accent READ accent NOTIFY accentChanged)
    Q_PROPERTY(QString shade READ shade NOTIFY accentChanged)
    Q_PROPERTY(double zoom READ zoom NOTIFY zoomChanged)

public:
    explicit Kite(QObject *parent = nullptr) : QObject(parent) {
        m_size = readSize();
        m_again.setSingleShot(true);
        connect(&m_again, &QTimer::timeout, this, &Kite::open);
        connect(&m_line, &QLocalSocket::connected, this, [this] {
            m_tries = 60;                       // it is there; whoever stops it now means it
            send({{"do", "watch"}, {"window", true}});
        });
        connect(&m_line, &QLocalSocket::readyRead, this, &Kite::read);
        connect(&m_line, &QLocalSocket::disconnected, this, &Kite::lost);
        connect(&m_line, &QLocalSocket::errorOccurred, this, &Kite::lost);
        connect(&m_themes, &QFileSystemWatcher::directoryChanged, this, &Kite::readAccent);
        readAccent();
    }

    void open() {
        // Pictures of the window are made with a state from a file.
        if (const QString file = qEnvironmentVariable("KITE_WINDOW_STATE"); !file.isEmpty()) {
            QFile from(file);
            if (from.open(QIODevice::ReadOnly))
                m_state = QJsonDocument::fromJson(from.readAll()).object().toVariantMap();
            emit stateChanged();
            return;
        }
        m_line.connectToServer(runtime() + "/control.sock");
    }

    // Before the window goes: nothing may call into it after that.
    void close() {
        m_line.disconnect(this);
        m_again.stop();
        m_waiting.clear();
        m_line.abort();
    }

    // Kite was installed anew under this window, so it makes way for the new one.
    bool makesWay() const { return m_makesWay; }

    QVariantMap state() const { return m_state; }
    bool ready() const { return !m_state.isEmpty(); }
    QString accent() const { return m_accent; }
    QString shade() const { return m_shade; }
    double zoom() const { return m_size / 100.0; }

    // `then` is called with (value, error, detail).
    Q_INVOKABLE void ask(const QVariantMap &wish, const QJSValue &then = {}) {
        QJsonObject line = QJsonObject::fromVariantMap(wish);
        line["id"] = ++m_count;
        if (then.isCallable())
            m_waiting[m_count] = then;
        send(line);
    }
    Q_INVOKABLE void copy(const QString &text) { QGuiApplication::clipboard()->setText(text); }
    Q_INVOKABLE void openOutside(const QString &what) {
        QProcess opener;
        QProcessEnvironment environment = QProcessEnvironment::systemEnvironment();
        for (const QString &name : std::as_const(ownSettings))
            environment.remove(name);
        opener.setProcessEnvironment(environment);
        opener.setProgram("xdg-open");
        opener.setArguments({what});
        opener.setStandardOutputFile(QProcess::nullDevice());
        opener.setStandardErrorFile(QProcess::nullDevice());
        opener.startDetached();
    }
    Q_INVOKABLE void larger(int steps) {
        m_size = steps ? std::clamp(m_size + steps * 10, 60, 200) : 100;
        QDir().mkpath(QFileInfo(sizeFile()).path());
        if (QFile file(sizeFile()); file.open(QIODevice::WriteOnly))
            file.write(QByteArray::number(m_size));
        emit zoomChanged();
    }

signals:
    void stateChanged();
    void accentChanged();
    void zoomChanged();

private:
    static QString sizeFile() { return QStandardPaths::writableLocation(QStandardPaths::GenericStateLocation) + "/kite/text-size"; }
    static int readSize() {
        QFile file(sizeFile());
        const int size = file.open(QIODevice::ReadOnly) ? file.readAll().trimmed().toInt() : 100;
        return size >= 60 && size <= 200 ? size : 100;
    }

    void send(const QJsonObject &line) {
        if (m_line.state() == QLocalSocket::ConnectedState)
            m_line.write(QJsonDocument(line).toJson(QJsonDocument::Compact) + "\n");
    }

    void read() {
        while (m_line.canReadLine()) {
            const QJsonObject line = QJsonDocument::fromJson(m_line.readLine()).object();
            if (line.contains("state")) {
                m_state = line["state"].toObject().toVariantMap();
                const QString build = m_state["build"].toString();
                if (!m_build.isEmpty() && build != m_build && !qEnvironmentVariableIsSet("OMARCHY_LOOK_SCREENSHOT")) {
                    m_makesWay = true;
                    QCoreApplication::quit();
                    return;
                }
                m_build = build;
                emit stateChanged();
            } else if (auto then = m_waiting.find(line["reply"].toInt()); then != m_waiting.end()) {
                const QJSValue function = *then;
                m_waiting.erase(then);
                QJSEngine *engine = qjsEngine(this);
                function.call({engine->toScriptValue(line["value"].toVariant()), line["error"].toString(), line["detail"].toString()});
            }
        }
    }

    void lost() {
        m_waiting.clear();
        if (!m_state.isEmpty()) {
            m_state.clear();
            emit stateChanged();
        }
        // More than once, as the service of a window that was just closed may still be leaving.
        if (m_tries % 10 == 0 && m_tries < 60 && qEnvironmentVariableIsEmpty("KITE_ROOT"))
            QProcess::startDetached("systemctl", {"--user", "start", "kite.service"});
        ++m_tries;
        m_again.start(300);
    }

    // The colour of the Omarchy theme, if this is Omarchy, and whether it is light or dark.
    void readAccent() {
        const QString current = QDir::homePath() + "/.local/state/omarchy/current";
        for (const QString &folder : {current, current + "/theme"})
            if (QDir(folder).exists() && !m_themes.directories().contains(folder))
                m_themes.addPath(folder);
        QString found, shade;
        if (QFile file(current + "/theme/colors.toml"); file.open(QIODevice::ReadOnly)) {
            const QString text = file.readAll();
            const auto value = [&text](const QString &name, const QString &kind) {
                return QRegularExpression("^\\s*(?:" + name + ")\\s*=\\s*[\"']?(" + kind + ")", QRegularExpression::MultilineOption).match(text).captured(1);
            };
            found = value("accent", "#[0-9a-fA-F]{6}");
            shade = value("mode|theme_type", "light|dark");
            if (shade.isEmpty() && QFile::exists(current + "/theme/light.mode"))
                shade = "light";
            if (const QColor ground(value("background", "#[0-9a-fA-F]{6}")); shade.isEmpty() && ground.isValid())
                shade = ground.red() + ground.green() + ground.blue() > 382 ? "light" : "dark";
        }
        if (found != m_accent || shade != m_shade) {
            m_accent = found;
            m_shade = shade;
            emit accentChanged();
        }
    }

    QLocalSocket m_line;
    QTimer m_again;
    QFileSystemWatcher m_themes;
    QVariantMap m_state;
    QHash<int, QJSValue> m_waiting;
    QString m_accent, m_shade, m_build;
    bool m_makesWay = false;
    int m_count = 0, m_size = 100, m_tries = 0;
};

namespace {

// A second launch brings the window that is already open to the front.
bool alreadyOpen(const QString &path) {
    QLocalSocket socket;
    socket.connectToServer(path);
    if (!socket.waitForConnected(200))
        return false;
    socket.write(qgetenv("XDG_ACTIVATION_TOKEN") + "\n");
    socket.waitForBytesWritten(300);
    return true;
}

void listen(QLocalServer &server, const QString &path, QQuickWindow *window) {
    QLocalServer::removeServer(path);
    server.setSocketOptions(QLocalServer::UserAccessOption);
    server.listen(path);
    QObject::connect(&server, &QLocalServer::newConnection, window, [&server, window] {
        QLocalSocket *socket = server.nextPendingConnection();
        QObject::connect(socket, &QLocalSocket::disconnected, socket, &QObject::deleteLater);
        QObject::connect(socket, &QLocalSocket::readyRead, window, [socket, window] {
            if (const QByteArray token = socket->readLine(500).trimmed(); !token.isEmpty())
                qputenv("XDG_ACTIVATION_TOKEN", token);
            window->show();
            window->raise();
            window->requestActivate();
        });
    });
}

// Draws the window into a file and ends, for looking at it without a screen.
void takePicture(QGuiApplication &app, QQuickWindow *window) {
    const QString shot = qEnvironmentVariable("OMARCHY_LOOK_SCREENSHOT");
    if (shot.isEmpty())
        return;
    if (const QStringList size = qEnvironmentVariable("OMARCHY_LOOK_SIZE").split('x'); size.size() == 2)
        window->resize(size[0].toInt(), size[1].toInt());
    if (const QString page = qEnvironmentVariable("KITE_WINDOW_PAGE"); !page.isEmpty()) {
        window->setProperty("adding", page.startsWith("add:") ? page.mid(4) : QString());
        window->setProperty("open", page.startsWith("add:") ? QStringLiteral("add") : page);
    }
    if (const double down = qEnvironmentVariable("KITE_WINDOW_DOWN").toDouble(); down > 0)
        QTimer::singleShot(700, window, [window, down] { window->setProperty("scrolled", down); });
    QTimer::singleShot(1200, &app, [window, shot] {
        window->grabWindow().save(shot);
        QCoreApplication::quit();
    });
}

} // namespace

int main(int argc, char *argv[]) {
    const rlimit none{0, 0};
    setrlimit(RLIMIT_CORE, &none);
    const bool picture = qEnvironmentVariableIsSet("OMARCHY_LOOK_SCREENSHOT");
    {
        QCoreApplication app(argc, argv);
        if (!picture && alreadyOpen(runtime() + "/window.sock"))
            return 0;
        if (!qEnvironmentVariableIsSet("QT_SCALE_FACTOR"))
            put("QT_SCALE_FACTOR", QByteArray::number(desktopScale(), 'f', 4));
    }
    drawWithoutCard();
    QGuiApplication app(argc, argv);
    const QByteArray program = QFile::encodeName(app.applicationFilePath()); // now, as a newer Kite may take its place
    app.setApplicationName("kite");
    app.setApplicationDisplayName("Kite");
    app.setDesktopFileName("kite");
    app.styleHints()->setUseHoverEffects(true);

    // Beside the program once installed, one folder up in the source.
    QDir here(app.applicationDirPath());
    for (int up = 0; up < 3 && !here.exists("window/qml/Main.qml"); ++up)
        here.cdUp();
    app.setWindowIcon(QIcon(here.filePath("share/kite.svg")));
    QFontDatabase::addApplicationFont(here.filePath("share/Inter.ttf"));
    QFont font("Inter");
    font.setPixelSize(14);
    app.setFont(font);
    QQuickWindow::setTextRenderType(QQuickWindow::NativeTextRendering);

    Kite kite;
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("kite", &kite);
    engine.load(QUrl::fromLocalFile(here.filePath("window/qml/Main.qml")));
    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().value(0));
    if (!window)
        return 1;
    kite.open();
    QLocalServer server;
    if (!picture) {
        QDir().mkpath(runtime());
        listen(server, runtime() + "/window.sock", window);
    }
    takePicture(app, window);
    const int code = app.exec();
    kite.close();
    if (kite.makesWay()) {
        server.close();
        for (const QString &name : std::as_const(ownSettings))
            qunsetenv(name.toLocal8Bit().constData());
        execl(program.constData(), program.constData(), static_cast<char *>(nullptr));
    }
    return code;
}

#include "main.moc"
