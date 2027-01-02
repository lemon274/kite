// The real window with a made-up service: drawn offscreen, driven with keys and clicks.
#include <QJSEngine>
#include <QJSValue>
#include <QJsonDocument>
#include <QJsonObject>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickWindow>
#include <QTest>

class Kite : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap state MEMBER state NOTIFY stateChanged)
    Q_PROPERTY(bool ready READ ready NOTIFY stateChanged)
    Q_PROPERTY(QString accent MEMBER accent NOTIFY stateChanged)
    Q_PROPERTY(double zoom MEMBER zoom NOTIFY zoomChanged)

public:
    QVariantMap state, value;
    QString accent, error;
    double zoom = 1;
    bool silent = false;        // it takes a while to answer, until answer()
    QJSValue waiting;
    QList<QVariantMap> asked;
    bool ready() const { return !state.isEmpty(); }
    void show(const QVariantMap &next) {
        state = next;
        emit stateChanged();
        QTest::qWait(30);
    }
    Q_INVOKABLE void ask(const QVariantMap &wish, const QJSValue &then = {}) {
        asked << wish;
        if (silent)
            waiting = then;
        else if (then.isCallable())
            then.call({qjsEngine(this)->toScriptValue(value), error, QString()});
    }
    void answer() { waiting.call({qjsEngine(this)->toScriptValue(value), error, QString()}); }
    Q_INVOKABLE void copy(const QString &) {}
    Q_INVOKABLE void openOutside(const QString &) {}
    Q_INVOKABLE void larger(int) {}

signals:
    void stateChanged();
    void zoomChanged();
};

class Window : public QObject {
    Q_OBJECT
    QVariantMap states;
    QStringList warnings;
    Kite *kite = nullptr;
    QQmlApplicationEngine *engine = nullptr;
    QQuickWindow *window = nullptr;

    QVariantMap state(const QString &name) const { return states[name].toMap(); }
    QString shown() const { return window->property("shown").toString(); }

    void open(const QString &name, int width, int height) {
        kite = new Kite;
        kite->state = state(name);
        engine = new QQmlApplicationEngine;
        connect(engine, &QQmlEngine::warnings, this, [this](const QList<QQmlError> &found) { for (const auto &one : found) warnings << one.toString(); });
        engine->rootContext()->setContextProperty("kite", kite);
        engine->load(QUrl::fromLocalFile(QStringLiteral(SOURCE) + "/qml/Main.qml"));
        window = qobject_cast<QQuickWindow *>(engine->rootObjects().value(0));
        QVERIFY(window);
        resize(width, height);
        window->requestActivate();
        QVERIFY(QTest::qWaitForWindowActive(window));
    }
    void resize(int width, int height) {
        window->resize(width, height);
        QTest::qWait(60);
    }

    static void each(QQuickItem *item, const std::function<void(QQuickItem *)> &look) {
        if (!item->isVisible())
            return;
        look(item);
        for (QQuickItem *child : item->childItems())
            each(child, look);
    }
    QQuickItem *find(const QString &text) {
        QQuickItem *found = nullptr;
        each(window->contentItem(), [&](QQuickItem *item) {
            if (!found && item->property("text").toString() == text && item->inherits("QQuickAbstractButton"))
                found = item;
        });
        return found;
    }
    bool says(const QString &text) {
        bool found = false;
        each(window->contentItem(), [&](QQuickItem *item) { found = found || item->property("text").toString() == text; });
        return found;
    }
    void click(const QString &text) {
        QQuickItem *button = find(text);
        QVERIFY2(button, qPrintable(text));
        QTest::mouseClick(window, Qt::LeftButton, {}, button->mapToScene(QPointF(button->width() / 2, button->height() / 2)).toPoint());
        QTest::qWait(30);
    }
    // Everything that says something lies inside the window, from left to right.
    QStringList outside() {
        QStringList found;
        each(window->contentItem(), [&](QQuickItem *item) {
            const QString text = item->property("text").toString();
            if (text.isEmpty() || item->width() <= 0)
                return;
            const QRectF at = item->mapRectToScene(QRectF(0, 0, item->width(), item->height()));
            if (at.left() < -0.5 || at.right() > window->width() + 0.5)
                found << QString("%1 (%2 to %3 of %4)").arg(text.left(40)).arg(at.left()).arg(at.right()).arg(window->width());
        });
        return found;
    }

private slots:
    void initTestCase() {
        QFile file(QStringLiteral(SOURCE) + "/../tests/window.json");
        QVERIFY(file.open(QIODevice::ReadOnly));
        states = QJsonDocument::fromJson(file.readAll()).object().toVariantMap();
        QVERIFY(states.size() > 4);
    }
    void cleanup() {
        delete engine;
        delete kite;
        engine = nullptr;
        kite = nullptr;
        QCOMPARE(warnings, QStringList());
    }

    void nothingRunsOutOfTheWindow_data() {
        QTest::addColumn<QString>("name");
        QTest::addColumn<QString>("page");
        for (const QString &name : states.keys())
            for (const char *page : {"", "add", "settings"})
                QTest::newRow(qPrintable(name + " " + page)) << name << page;
        for (const char *page : {"p", "s", "e", "add:image", "add:music", "add:transcript"})
            QTest::newRow(qPrintable(QString("makers ") + page)) << "makers" << page;
    }
    void nothingRunsOutOfTheWindow() {
        QFETCH(QString, name);
        QFETCH(QString, page);
        open(name, 1080, 4000);                         // so that Advanced can be reached
        if (page.startsWith("add:"))
            window->setProperty("adding", page.section(':', 1));
        if (!page.isEmpty())
            window->setProperty("open", page.section(':', 0, 0));
        if (find("Advanced")) {
            click("Advanced");
            QVERIFY(find("Hide advanced"));
        }
        for (int width : {1080, 760, 420, 640, 1500, 1920, 515}) {   // wide to narrow is the way it broke
            resize(width, 700);
            QVERIFY2(outside().isEmpty(), qPrintable(QString("%1 wide: ").arg(width) + outside().join("; ")));
        }
    }

    void theListScrolls() {
        open("many", 1080, 600);
        QQuickItem *settings = find("Settings"), *add = find("Add a model");
        QVERIFY(settings && add);
        QQuickItem *flick = add;
        while (flick && !flick->property("contentY").isValid())
            flick = flick->parentItem();
        QVERIFY(flick);
        QVERIFY(flick->property("contentHeight").toDouble() > flick->height());
        QVERIFY(flick->mapToScene(QPointF(0, flick->height())).y() < settings->mapToScene(QPointF(0, 0)).y());
    }

    void aModelStaysInViewWhenItLeavesTheCard() {
        open("second", 1080, 820);
        const QString id = shown();
        QCOMPARE(id, "g");
        QTest::qWait(30);
        kite->show(state("off"));
        QCOMPARE(shown(), id);
        kite->show(state("ready"));       // now the other one is in use
        QCOMPARE(shown(), id);
    }

    void aDownloadIsFollowedToItsModel() {
        open("ready", 1080, 820);
        kite->value = {{"id", "x"}, {"file", "/m/new.gguf"}};
        QMetaObject::invokeMethod(window, "follow", Q_ARG(QString, "x"), Q_ARG(QString, "/m/new.gguf"));
        QTest::qWait(30);
        QVariantMap next = state("ready");
        next["getting"] = QVariantList{QVariantMap{{"id", "x"}, {"name", "dory-2.0"}, {"title", "Dory 2.0"}, {"file", "/m/new.gguf"}, {"done", 5}, {"total", 10}, {"what", "getting"}, {"error", ""}}};
        kite->show(next);
        QCOMPARE(shown(), "getting:x");
        QVERIFY(!find("Copy model name"));
        next = state("ready");
        QVariantList models = next["models"].toList();
        QVariantMap second = models[0].toMap();         // the same name as before, another file
        second["id"] = "new";
        second["file"] = "/m/new.gguf";
        models << second;
        next["models"] = models;
        kite->show(next);
        QCOMPARE(shown(), "new");
    }

    void aCancelledDownloadLeavesTheModelInView() {
        open("second", 1080, 820);                      // g is on the card, d isn't
        window->setProperty("open", "add");
        kite->value = {{"id", "x"}, {"file", "/m/new.gguf"}};
        QMetaObject::invokeMethod(window, "follow", Q_ARG(QString, "x"), Q_ARG(QString, "/m/new.gguf"));
        QTest::qWait(30);                               // the service tells of it a moment later
        QVariantMap next = state("second");
        next["getting"] = QVariantList{QVariantMap{{"id", "x"}, {"name", "new"}, {"title", "New"}, {"file", "/m/new.gguf"}, {"done", 5}, {"total", 10}, {"what", "getting"}, {"error", ""}}};
        kite->show(next);
        QCOMPARE(shown(), "getting:x");
        kite->show(state("second"));                    // cancelled
        QCOMPARE(shown(), "g");
        kite->show(state("ready"));                     // now d is in use, and g isn't
        QCOMPARE(shown(), "g");
    }

    void aSecondSizeShowsNoNameToConnectWith() {
        for (const QString &name : {QString("other"), QString("dory-2.0")}) {
            open("ready", 1920, 900);
            QVariantMap next = state("ready");
            next["getting"] = QVariantList{QVariantMap{{"id", "x"}, {"name", name}, {"title", "New"}, {"file", "/m/new.gguf"}, {"done", 5}, {"total", 10}, {"what", "getting"}, {"error", ""}}};
            kite->show(next);
            window->setProperty("open", "getting:x");
            QTest::qWait(30);
            QCOMPARE(says("Connect an app"), name == "other");
            if (name == "other")
                cleanup();
        }
    }

    void aTroubleWithNoModelIsOnEveryPage() {
        open("ready", 1080, 1600);
        const QVariantMap trouble = state("ready")["troubles"].toList()[0].toMap();
        for (const char *page : {"add", "settings", "g", "d"}) {
            window->setProperty("open", page);
            QTest::qWait(30);
            QVERIFY2(says(trouble["title"].toString()), page);
        }
        QQuickItem *hide = nullptr;
        each(window->contentItem(), [&](QQuickItem *item) { if (item->property("hint").toString() == "Hide this") hide = item; });
        QVERIFY(hide);
        QTest::mouseClick(window, Qt::LeftButton, {}, hide->mapToScene(QPointF(hide->width() / 2, hide->height() / 2)).toPoint());
        QCOMPARE(kite->asked.last()["trouble"], trouble["key"]);
    }

    void theFileThatIsShownIsAskedFor() {
        open("empty", 1080, 820);
        kite->value = {{"repo", "a/b"}, {"title", "B"}, {"by", "a"}, {"best", 1}, {"sizes", QVariantList{QVariantMap{{"title", "Big"}, {"note", ""}, {"text", "9 GB"}, {"file", "big.gguf"}, {"main", true}}, QVariantMap{{"title", "Small"}, {"note", ""}, {"text", "4 GB"}, {"file", "small.gguf"}, {"main", true}}}}};
        click("Get it");
        QCOMPARE(kite->asked.last()["do"].toString(), "get");
        QCOMPARE(kite->asked.last()["file"].toString(), "small.gguf");
    }

    void whatThisPCIsGoodForIsSaid() {
        open("empty", 1080, 900);
        QVariantMap next = state("empty");
        next["card"] = QVariantMap{{"name", "RTX 5080"}, {"total", 17179869184.0}, {"free", 1e10}, {"ours", 0}, {"others", QVariantList{}}};
        next["memory"] = QVariantMap{{"total", 68719476736.0}, {"free", 4e10}, {"ours", 0}};
        next["largest"] = QVariantMap{{"whole", QVariantMap{{"bytes", 14431090114.0}, {"scale", 25}}}, {"experts", QVariantMap{{"bytes", 59787624727.0}, {"scale", 105}}}};
        kite->show(next);
        QVERIFY(says("Your RTX 5080 can run models of up to 13 GB, about 25B. With your 64 GB of memory, a mixture of experts can be up to 56 GB, about 105B."));
        next["largest"] = QVariantMap{{"whole", QVariantMap{{"bytes", 14431090114.0}, {"scale", 25}}}, {"experts", QVariant()}};
        kite->show(next);
        QVERIFY(says("Your RTX 5080 can run models of up to 13 GB, about 25B."));
    }

    void eachSizeSaysWhetherItFits() {
        open("empty", 1080, 900);
        auto size = [](const char *title, const char *level, const char *text) {
            return QVariantMap{{"title", title}, {"note", QString(title) + " note"}, {"text", "9 GB"}, {"file", QString(title) + ".gguf"}, {"from", "a/b"}, {"main", true}, {"fit", QVariantMap{{"level", level}, {"text", text}, {"more", QString(title) + " more."}, {"context", 65536}}}};
        };
        kite->value = {{"repo", "a/b"}, {"title", "B"}, {"by", "a"}, {"best", 1}, {"mixture", "Mixture of experts"}, {"sizes", QVariantList{size("Big", "large", "Too large for this PC."), size("Small", "fits", "Fits your PC. Room for 64K of context.")}}};
        click("Other sizes");
        QTest::qWait(30);
        QVERIFY(says("Mixture of experts") && says("Too large for this PC.") && says("Fits your PC. Room for 64K of context."));
        QVERIFY(says("Small note. Small more."));        // of the one that is chosen
        bool other = false;
        each(window->contentItem(), [&](QQuickItem *item) { other = other || (item->isVisible() && item->property("text").toString().contains("Big more.")); });
        QVERIFY(!other);
    }

    void eachSizeHasItsOwnButton() {
        open("empty", 1080, 700);
        QVariantList sizes;
        for (int i = 0; i < 23; ++i)
            sizes << QVariantMap{{"title", QString("Q%1").arg(i)}, {"note", "Good"}, {"text", "9 GB"}, {"file", QString("%1.gguf").arg(i)}, {"from", "a/b"}, {"main", i < 3}};
        kite->value = {{"repo", "a/b"}, {"title", "B"}, {"by", "a"}, {"best", 1}, {"name", "b"}, {"sizes", sizes}};
        click("Other sizes");
        QTest::qWait(400);
        auto row = [&](const QString &title) {
            QQuickItem *found = nullptr;
            each(window->contentItem(), [&](QQuickItem *item) { if (item->property("modelData").toMap()["title"].toString() == title && item->property("taken").isValid()) found = item; });
            return found;
        };
        QVERIFY(row("Q1") && !row("Q9"));
        const double top = row("Q0")->mapToScene(QPointF(0, 0)).y(), end = row("Q2")->mapToScene(QPointF(0, row("Q2")->height())).y();
        QVERIFY2(top > 0 && end < 700, qPrintable(QString("%1 %2").arg(top).arg(end)));        // the page went to what the click brought
        click("Every size its maker has");
        QTest::qWait(400);
        QVERIFY(row("Q22"));                            // all of them, at once
        QTest::mouseMove(window, row("Q4")->mapToScene(QPointF(60, 20)).toPoint());
        QTest::qWait(30);
        QQuickItem *button = nullptr;
        each(row("Q4"), [&](QQuickItem *item) { if (item->property("text").toString() == "Get it" && item->inherits("QQuickAbstractButton")) button = item; });
        QVERIFY(button && button->isEnabled() && button->opacity() == 1);
        const QPoint at = button->mapToScene(QPointF(button->width() / 2, button->height() / 2)).toPoint();
        QVERIFY(at.y() > 0 && at.y() < 700);
        QTest::mouseMove(window, at);
        QTest::qWait(30);
        QVERIFY(button->isEnabled());                   // also with the pointer on it
        QTest::mouseClick(window, Qt::LeftButton, {}, at);
        QCOMPARE(kite->asked.last()["do"].toString(), "get");
        QCOMPARE(kite->asked.last()["file"].toString(), "4.gguf");
    }

    void theModelItselfDoesNotHideItsName() {
        QVariantMap next = state("ready");              // its file is here, its engine isn't yet
        const QVariantMap here = next["models"].toList()[0].toMap();
        next["getting"] = QVariantList{QVariantMap{{"id", "x"}, {"name", here["name"]}, {"title", "New"}, {"file", here["file"]}, {"done", 10}, {"total", 10}, {"what", "here"}, {"error", ""}}};
        open("ready", 1080, 900);
        kite->show(next);
        window->setProperty("open", "getting:x");
        for (int width : {1080, 1920}) {
            resize(width, 900);
            QVERIFY(says("Connect an app"));
        }
    }

    void whatIsHereCanBeOpened() {
        open("ready", 1080, 1600);
        QVariantMap next = state("ready");
        QVariantList suggestions = next["suggestions"].toList();
        QVariantMap second = suggestions[1].toMap();
        second["have"] = true;
        suggestions[1] = second;
        next["suggestions"] = suggestions;
        kite->show(next);
        window->setProperty("open", "add");
        QTest::qWait(30);
        click("Open");
        QCOMPARE(shown(), "g");
    }

    void aFullDiskIsSaidBeforehand() {
        open("empty", 1080, 1200);                      // there is room for 4 GB
        kite->value = {{"repo", "a/b"}, {"title", "B"}, {"by", "a"}, {"best", 0}, {"sizes", QVariantList{QVariantMap{{"title", "Big"}, {"note", ""}, {"text", "9 GB"}, {"file", "big.gguf"}, {"main", true}, {"all", 9e9}}, QVariantMap{{"title", "Small"}, {"note", ""}, {"text", "2 GB"}, {"file", "small.gguf"}, {"main", true}, {"all", 2e9}}}}};
        auto count = [&] {
            int said = 0;
            each(window->contentItem(), [&](QQuickItem *item) { said += item->property("text").toString() == "The disk has no room for it."; });
            return said;
        };
        const int before = count();                     // of the suggestions
        click("Other sizes");
        QCOMPARE(count(), before + 1);
    }

    void aSizeSaysExactlyWhatItIs() {
        open("empty", 1080, 1200);
        QVERIFY(says("All on the card (UD-Q2_K_XL), a download of 11.6 GB.") && says("The disk has no room for it."));
        const QVariantMap known{{"title", "Best answers"}, {"note", "Meta's own file"}, {"text", "16.2 GB"}, {"file", "Glimmer-INT4-Q4_K.gguf"}, {"main", true}, {"all", 1e9}, {"quant", "INT4-Q4_K"}, {"bits_each", 4.5}, {"from", "meta-models/Glimmer-GGUF"}, {"pictures", 1717986918.0}};
        const QVariantMap plain{{"title", "Q8_0"}, {"note", ""}, {"text", "2 GB"}, {"file", "deep/small-Q8_0.gguf"}, {"main", true}, {"all", 2e9}, {"quant", "Q8_0"}, {"bits_each", 0}, {"from", "a/b"}, {"pictures", 0}};
        kite->value = {{"repo", "a/b"}, {"title", "Glimmer 1.5"}, {"by", "Meta"}, {"best", 0}, {"sizes", QVariantList{known, plain}}};
        click("Other sizes");
        QVERIFY(says("INT4-Q4_K") && says("16.2 GB download") && says("meta-models/Glimmer-GGUF/Glimmer-INT4-Q4_K.gguf, 4.5 bits a weight"));
        int said = 0;
        each(window->contentItem(), [&](QQuickItem *item) { said += item->property("text").toString() == "Q8_0"; });
        QCOMPARE(said, 1);                              // not twice in one row
        kite->value = {{"repo", "a/b"}, {"title", "Small"}, {"by", "a"}, {"best", 0}, {"sizes", QVariantList{plain}}};
        click("Other sizes");                           // all from one place, which is then said once
        QVERIFY(says("small-Q8_0.gguf") && says("huggingface.co/a/b"));
    }

    void aSearchSaysHowOftenEachIsUsed() {
        open("empty", 1080, 1200);
        kite->value = {{"list", QVariantList{QVariantMap{{"repo", "a/popular"}, {"downloads", 1234567}}, QVariantMap{{"repo", "b/new"}, {"downloads", 12}}}}};
        click("Other sizes");
        QVERIFY(says("1.2M downloads") && says("12 downloads"));
        kite->value = {{"repo", "a/popular"}, {"title", "Popular"}, {"by", "a"}, {"best", 0}, {"sizes", QVariantList{}}};
        click("a/popular");
        QCOMPARE(kite->asked.last()["text"].toString(), "a/popular");
    }

    void whatAClickDoesIsSaid() {
        open("ready", 1080, 1800);
        QVERIFY(says("About 24,600 words. How much of a chat it can remember. Longer takes more of the card. Changing it loads the model again."));
        QVERIFY(says("GB of the card"));
        window->setProperty("open", "g");
        QTest::qWait(30);
        QVERIFY(says("Not on the card. It loads by itself when an app asks for it. Dory 2.0 leaves the card for it then."));
        QVERIFY(says("About 24,600 words. How much of a chat it can remember. Longer takes more of the card."));
        QVERIFY(says("30B, by Meta, 14.6 GB, INT4-Q4_K, can look at pictures"));
    }

    void whatIsSpreadNeedsAtLeastThatMuch() {
        open("ready", 1080, 1800);
        QVariantMap next = state("ready");
        QVariantList models = next["models"].toList();
        for (QVariant &one : models) {
            QVariantMap model = one.toMap();
            model["spread"] = true;
            one = model;
        }
        next["models"] = models;
        kite->show(next);
        QVERIFY(says("GB of the card, at least") && !says("GB of the card"));
    }

    // Another engine for a model: on its way, here, and what can be done with two of them.
    void anotherEngineIsFollowed() {
        open("ready", 1080, 1800);
        const auto with = [&](const QVariantMap &engine) {
            QVariantMap next = state("ready");
            QVariantList models = next["models"].toList();
            for (QVariant &one : models) {
                QVariantMap model = one.toMap(), its = model["engine"].toMap();
                its["title"] = "llama.cpp";
                its["ready"] = true;
                its.insert(engine);
                model["engine"] = its;
                one = model;
            }
            next["models"] = models;
            kite->show(next);
        };
        QVERIFY(!find("Compare engines"));
        const QVariantMap step{{"step", "engine"}, {"done", 200}, {"total", 700}};
        QVariantMap coming{{"id", "e1"}, {"title", "Strata"}, {"error", ""}, {"total", 0}, {"left", 120}, {"engine", step}};
        with({{"chosen", "Strata"}, {"here", 1}, {"getting", coming}});
        QVERIFY(says("Getting Strata, about 2 min left. Until then it runs on llama.cpp."));
        QVERIFY(find("Cancel") && !find("Try again") && !find("Compare engines"));
        coming["error"] = "GitHub can't be reached.";
        with({{"chosen", "Strata"}, {"here", 1}, {"getting", coming}});
        QVERIFY(says("Strata didn't come: GitHub can't be reached.") && find("Try again"));
        with({{"title", "Strata"}, {"chosen", "Strata"}, {"here", 2}, {"getting", QVariant()}});
        click("Compare engines");
        QCOMPARE(kite->asked.last()["do"].toString(), QString("compare"));
    }

    void fourKindsEachHaveTheirPlace() {
        open("makers", 1080, 1800);
        QStringList heads;
        each(window->contentItem(), [&](QQuickItem *item) {
            const QString text = item->property("text").toString();
            if (!item->inherits("QQuickAbstractButton") && QStringList{"Language", "Pictures", "Music", "Speech to text"}.contains(text)) heads << text;
        });
        QCOMPARE(heads, QStringList({"Language", "Pictures", "Music", "Speech to text"}));
        click("Add a model");
        QVERIFY(says("Something else") && !says("Best for this PC"));       // a link leads to a language model
        click("Music");
        QVERIFY(says("Best for this PC") && says("ACE Music V1 Flash") && says("MiniMax Music 3") && !says("Something else") && !says("Ming-Image 0.2"));
        click("Pictures");
        QVERIFY(says("Ming-Image 0.2") && !says("MiniMax Music 3"));
    }

    void withoutOtherKindsThereIsOnlyLanguage() {       // as on Windows, so far
        open("ready", 1080, 1800);
        click("Add a model");
        QVERIFY(says("Something else") && !says("Pictures") && !find("Music"));
        window->setProperty("open", "settings");
        QTest::qWait(30);
        QVERIFY(!says("After a picture or music") && !says("Speech to text runs"));
    }

    void whatIsTooLargeCanBeHadAnyway() {
        open("makers", 1080, 2600);
        window->setProperty("adding", "image");
        window->setProperty("open", "add");
        QTest::qWait(30);
        QVERIFY(says("Too large for this PC. It needs 18.0 GB of a card, and yours has 16 GB."));
        kite->value = state("makers")["studio"].toMap()["image"].toList().last().toMap();
        kite->value["repo"] = "";
        for (QVariantList sizes = kite->value["sizes"].toList(); QVariant &one : sizes) {
            QVariantMap with = one.toMap();
            with["file"] = "a.gguf";
            one = with;
            kite->value["sizes"] = sizes;
        }
        click("Get it anyway");
        QCOMPARE(kite->asked.last()["do"].toString(), "get");
    }

    void aMakerHasItsOwnPage() {
        open("makers", 1080, 1800);
        window->setProperty("open", "p");
        QTest::qWait(30);
        QVERIFY(says("A picture takes") && says("On this PC, at 1024 × 1024") && says("After a picture or music") && !says("Speech to text runs"));
        click("The language model comes back");
        QCOMPARE(kite->asked.last()["do"].toString(), "change");
        QCOMPARE(kite->asked.last()["value"].toString(), "back");
        window->setProperty("open", "e");
        QTest::qWait(30);
        QVERIFY(says("A minute of speech takes") && says("Speech to text runs") && !says("After a picture or music"));
        click("On the card");
        QCOMPARE(kite->asked.last()["value"].toString(), "card");
        window->setProperty("open", "s");
        QTest::qWait(30);
        QVERIFY(says("A minute of music takes") && says("It makes up to 10 minutes at once, with words or without."));
    }

    void theMemoryStaysInItsColumn() {
        open("ready", 1080, 900);
        const double gb = 1073741824;
        QVariantMap next = state("ready");
        next["memory"] = QVariantMap{{"total", 64.4 * gb}, {"free", 10.2 * gb}, {"ours", 32.9 * gb}};
        kite->show(next);
        double right = 0, edge = 0;
        each(window->contentItem(), [&](QQuickItem *item) {
            const QString text = item->property("text").toString();
            const double end = item->mapToScene(QPointF(item->width(), 0)).x();
            if (text == "Others 21.3 GB")
                right = end;
            if (text == "10.2 of 64 GB free")
                edge = end;
        });
        QVERIFY2(right > 0 && right <= edge, qPrintable(QString("%1 %2").arg(right).arg(edge)));
    }

    void kiteUpdatesItself() {
        open("settings", 1080, 1800);
        window->setProperty("open", "settings");
        QTest::qWait(30);
        QVERIFY(says("1.2 is out: Something is better. Something else is new. Updating closes Kite for a moment and takes the models off the card."));
        click("Update");
        QCOMPARE(kite->asked.last()["do"].toString(), "update_kite");
        QVariantMap next = state("settings"), newer = next["kite_newer"].toMap();
        newer["step"] = "installing";
        next["kite_newer"] = newer;
        kite->show(next);
        QVERIFY(says("Installing 1.2. That can take a minute, and then Kite opens again by itself."));
    }

    void whatOneHasToKnowIsSaid() {
        const QString warning = "Only for the app Odysseus.";
        open("ready", 1080, 1800);
        QVERIFY(!says(warning));
        QVariantMap next = state("ready");
        for (const char *list : {"suggestions", "models"}) {
            QVariantList all = next[list].toList();
            QVariantMap first = all[0].toMap();
            first["warning"] = warning;
            all[0] = first;
            next[list] = all;
        }
        kite->show(next);
        for (const QString &page : {QString("add"), next["models"].toList()[0].toMap()["id"].toString()}) {
            window->setProperty("open", page);
            QTest::qWait(30);
            QVERIFY2(says(warning), qPrintable(page));
        }
    }

    void addOnsAreOnlyThereWhenOneIsBroken() {
        open("settings", 1080, 1800);
        window->setProperty("open", "settings");
        QVERIFY(says("Add-ons that don't work") && says("mine (yours)") && says("NameError at mine.py:12") && !says("neighbours"));
        QVariantMap next = state("settings");
        QVariantList fine;
        for (const QVariant &one : next["addons"].toList())
            if (one.toMap()["error"].toString().isEmpty()) fine << one;
        QVERIFY(!fine.isEmpty());
        next["addons"] = fine;
        kite->show(next);
        QTest::qWait(30);
        QVERIFY(!says("Add-ons that don't work") && !says("Read again") && !says("Open the folder"));
    }

    void eachEngineHasItsOwnUpdates() {
        open("settings", 1080, 1800);
        window->setProperty("open", "settings");
        QVERIFY(says("llama.cpp b13800") && says("Strata v0.2.47") && says("v0.2.48 is out, 1.5 GB."));
        QList<QQuickItem *> buttons;            // the first is Kite's own
        each(window->contentItem(), [&](QQuickItem *item) { if (item->property("text").toString() == "Update" && item->inherits("QQuickAbstractButton")) buttons << item; });
        QCOMPARE(buttons.size(), 2);
        QMetaObject::invokeMethod(buttons[1], "click");
        QCOMPARE(kite->asked.last()["do"].toString(), "update");
        QCOMPARE(kite->asked.last()["engine"].toString(), "strata");
        QVariantMap next = state("settings");
        QVariantList updates = next["updates"].toList();
        QVariantMap strata = updates[1].toMap(), newer = strata["newer"].toMap();
        newer["step"] = "engine";
        newer["done"] = 800000000;
        strata["newer"] = newer;
        updates[1] = strata;
        next["updates"] = updates;
        kite->show(next);
        QVERIFY(says("Getting v0.2.48, 763 MB of 1.5 GB"));
        strata["newer"] = QVariantMap{{"engine", "strata"}, {"version", ""}, {"step", ""}, {"updated", true}};
        strata["version"] = "v0.2.48";
        strata["previous"] = "v0.2.47";
        updates[1] = strata;
        next["updates"] = updates;
        kite->show(next);
        QVERIFY(says("Updated. It is used from the next load on. If a model has trouble with it, go back."));
        click("Go back to v0.2.47");
        QCOMPARE(kite->asked.last()["do"].toString(), "previous");
        QCOMPARE(kite->asked.last()["engine"].toString(), "strata");
    }

    void samplingIsThereForWhoLooksForIt() {
        open("ready", 1080, 3000);
        QVariantMap next = state("ready");
        QVariantList models = next["models"].toList();
        auto with = [&](const QString &own) {
            for (QVariant &one : models) {
                QVariantMap model = one.toMap();
                model["sampling"] = QVariantMap{{"from", "a/b"}, {"known", true}, {"asked", true}, {"values", QVariantList{QVariantMap{{"key", "temperature"}, {"title", "Temperature"}, {"help", "Low"}, {"maker", "1"}, {"own", own}}, QVariantMap{{"key", "top_p"}, {"title", "Top P"}, {"help", "High"}, {"maker", "0.95"}, {"own", ""}}}}};
                one = model;
            }
            next["models"] = models;
            kite->show(next);
        };
        with("");
        window->setProperty("open", models[0].toMap()["id"]);
        QTest::qWait(30);
        QVERIFY(!says("Temperature"));
        click("Advanced");
        QTest::qWait(60);
        QVERIFY(says("Temperature") && says("Top P") && says("0.95") && !says("Go back to all of the maker's values"));
        QQuickItem *field = nullptr;
        each(window->contentItem(), [&](QQuickItem *item) { if (item->property("placeholderText").toString() == "1") field = item; });
        QVERIFY(field);
        field->forceActiveFocus();
        for (char key : {'0', '.', '3'})
            QTest::keyClick(window, key);
        with("");                                       // the state comes all the time, and typing goes on
        QVERIFY(field->hasActiveFocus());
        QCOMPARE(field->property("text").toString(), "0.3");
        QTest::keyClick(window, Qt::Key_Return);
        QCOMPARE(kite->asked.last()["key"].toString(), "temperature");
        QCOMPARE(kite->asked.last()["value"].toString(), "0.3");
        QMetaObject::invokeMethod(window->contentItem(), "forceActiveFocus");
        with("0.3");
        QCOMPARE(field->property("text").toString(), "0.3");
        click("Go back to all of the maker's values");
        QCOMPARE(kite->asked.last()["key"].toString(), "sampling");
        with("");
        QCOMPARE(field->property("text").toString(), "");
    }

    void aClickNeverMovesThePage() {
        // A button that is off while it is at work gives up the focus, and gets it back.
        for (int at = 0; at < 2; ++at) {
            open("settings", 1080, 520);
            window->setProperty("open", "settings");
            QVariantMap next = state("settings");
            next["kite_newer"] = QVariant();
            QVariantList updates = next["updates"].toList();
            QVariantMap first = updates[0].toMap();
            first["newer"] = QVariant();
            updates[0] = first;
            next["updates"] = updates;
            kite->show(next);
            QTest::qWait(30);
            QQuickItem *flick = nullptr;
            each(window->contentItem(), [&](QQuickItem *item) { if (item->inherits("QQuickFlickable") && item->width() > 400) flick = item; });
            QList<QQuickItem *> buttons;
            each(window->contentItem(), [&](QQuickItem *item) { if (item->property("text").toString() == "Check for updates" && item->inherits("QQuickAbstractButton")) buttons << item; });
            QCOMPARE(buttons.size(), 2);
            QQuickItem *button = buttons[at];
            for (double from_top : {-1.0, 60.0, 440.0}) {     // from the top of the page as well: there it went down
                flick->setProperty("contentY", from_top < 0 ? 0 : flick->property("contentY").toDouble() + button->mapToScene(QPointF(0, 0)).y() - from_top);
                QTest::qWait(30);
                const double before = flick->property("contentY").toDouble();
                kite->silent = true;                    // the answer takes a while
                if (from_top < 0) {                     // it is below the window's edge there
                    button->forceActiveFocus(Qt::MouseFocusReason);
                    QMetaObject::invokeMethod(button, "click");
                } else {
                    QTest::mouseClick(window, Qt::LeftButton, {}, button->mapToScene(QPointF(button->width() / 2, button->height() / 2)).toPoint());
                }
                QTest::qWait(30);
                QVERIFY(!button->isEnabled());
                QCOMPARE(flick->property("contentY").toDouble(), before);
                kite->silent = false;
                kite->answer();
                QTest::qWait(60);
                QVERIFY(button->isEnabled());
                QCOMPARE(flick->property("contentY").toDouble(), before);
            }
        }
    }

    void theKeyIsForOtherDevices() {
        open("settings", 1080, 1800);
        const QString key = state("settings")["network"].toMap()["key"].toString();
        QVERIFY(!says(key));                            // covered up on a model's page
        QVERIFY(says("Key for other devices"));
        window->setProperty("open", "settings");
        QTest::qWait(30);
        QVERIFY(says(key));
        click("Another key");
        QCOMPARE(kite->asked.last()["value"].toString(), "new");
    }

    void lightAndDark() {
        open("ready", 1080, 900);
        const auto light = [this] { return window->color().lightnessF() > 0.5; };
        QVariantMap next = state("ready"), settings = next["settings"].toMap();
        for (const QString &look : {QString("light"), QString("dark"), QString("light")}) {
            settings["look"] = look;
            next["settings"] = settings;
            kite->show(next);
            QCOMPARE(light(), look == "light");
        }
        kite->show({});                                 // the service is away for a moment
        QVERIFY(light());
    }

    void everyChoiceCanBeSeen() {
        open("long", 1080, 4000);
        click("Advanced");
        const QVariantList settings = state("long")["models"].toList()[0].toMap()["settings"].toList();
        for (int width : {1080, 760, 420, 380, 640, 1920}) {
            resize(width, 4000);
            for (const QVariant &setting : settings) {
                const QVariantList choices = setting.toMap()["choices"].toList();
                int seen = 0;
                each(window->contentItem(), [&](QQuickItem *item) {
                    if (!item->inherits("QQuickAbstractButton") || !item->property("wide").isValid())
                        return;
                    const QRectF at = item->mapRectToItem(item->parentItem()->parentItem(), QRectF(0, 0, item->width(), item->height()));
                    const bool inside = at.left() >= 0 && at.right() <= item->parentItem()->parentItem()->width() + 0.5 && at.bottom() <= item->parentItem()->parentItem()->height() + 0.5;
                    for (const QVariant &one : choices)
                        if (one.toMap()["label"] == item->property("text") && item->width() >= 18 && item->height() >= 18 && inside)
                            ++seen;
                });
                QVERIFY2(seen >= choices.size(), qPrintable(QString("%1 at %2: %3 of %4").arg(setting.toMap()["title"].toString()).arg(width).arg(seen).arg(choices.size())));
            }
        }
    }

    void aLongTitleStaysInTheWindow() {
        open("empty", 1080, 820);
        kite->value = {{"repo", "a/b"}, {"title", "Someone Example 4.5 8X3B MOE Extended Instruct experimental preview 18.4B"}, {"by", "someone"}, {"best", 0}, {"sizes", QVariantList{QVariantMap{{"title", "Q8_0"}, {"note", ""}, {"text", "18.2 GB"}, {"file", "big.gguf"}, {"main", true}}}}};
        QVariantMap next = state("empty");
        QVariantList suggestions = next["suggestions"].toList();
        QVariantMap first = suggestions[0].toMap();
        first["title"] = kite->value["title"];
        suggestions[0] = first;
        next["suggestions"] = suggestions;
        kite->show(next);
        click("Other sizes");
        QVERIFY(says("18.2 GB download"));
        for (int width : {1080, 760, 420, 380}) {
            resize(width, 820);
            QCOMPARE(outside(), QStringList());
        }
    }

    void whatTheModelRunsWithIsSaid() {
        open("own", 1080, 1600);
        QVERIFY(says("On the card now: Loops 1. What is chosen here counts from the next load."));
        kite->show(state("ready"));
        QVERIFY(!says("On the card now: Loops 1. What is chosen here counts from the next load."));
    }

    void theDotHardlyTakesTheProcessor() {
        QVariantMap busy = state("ready");
        QVariantList models = busy["models"].toList();
        QVariantMap one = models[0].toMap();
        for (const char *how : {"writing", "loading"}) {
            one["state"] = how;
            models[0] = one;
            busy["models"] = models;
            open("ready", 1080, 820);
            kite->show(busy);
            QTest::qWait(300);
            int drawn = 0;
            connect(window, &QQuickWindow::frameSwapped, this, [&drawn] { ++drawn; });
            QTest::qWait(1500);
            QVERIFY2(drawn >= 1 && drawn <= 6, qPrintable(QString("drawn %1 times in 1.5 s while %2").arg(drawn).arg(how)));
            cleanup();
        }
    }

    void aSlipOfTheFingerDoesNotCloseIt() {
        open("ready", 1080, 820);
        QTest::keyClick(window, Qt::Key_Q);
        QTest::qWait(30);
        QVERIFY(window->isVisible());
        QTest::keyClick(window, Qt::Key_Q, Qt::ControlModifier);
        QTest::qWait(30);
        QVERIFY(!window->isVisible());
    }

    void theLastReplyIsSaidAsItWas() {
        open("ready", 1080, 1600);
        QVariantMap next = state("ready");
        QVariantList models = next["models"].toList();
        QVariantMap one = models[0].toMap();
        const auto with = [&](const QVariantMap &last, const QVariant &measured, const QVariant &failed = {}) {
            one["last"] = last;
            one["measured"] = measured;
            one["failed"] = failed;
            models[0] = one;
            next["models"] = models;
            kite->show(next);
        };
        with({{"speed", 236.4}, {"wrote", 40}, {"long", false}, {"wait", 0.0144}, {"read", 4}, {"filled", 180}, {"room", 262144}}, 147.2);
        QVERIFY(says("147") && says("Measured with these settings") && !says("236"));
        QVERIFY(says("14") && says("ms"));
        QVERIFY(says("The last chat filled less than 1 % of the context, 180 tokens."));
        with({{"speed", 236.4}, {"wrote", 40}, {"long", false}, {"wait", 1.24}, {"read", 4}, {"filled", 60000}, {"room", 65536}}, {});
        QVERIFY(says("236") && says("In a short reply of 40 tokens"));
        QVERIFY(says("1.2") && says("s") && !says("ms"));
        QVERIFY(says("The last chat filled 92 % of the context, 60,000 tokens."));
        with({{"speed", 151.0}, {"wrote", 812}, {"long", true}, {"wait", 0}, {"read", 0}, {"filled", 65536}, {"room", 65536}}, 147.2, QVariantMap{{"when", 1767000000}, {"text", "It was too long."}});
        QVERIFY(says("151") && says("In a reply of 812 tokens. Measured with these settings: 147"));
        QVERIFY(says("The last chat filled the whole context, so its reply was cut short. Choose a longer context, or start a new chat in the app."));
        bool failed = false;
        each(window->contentItem(), [&](QQuickItem *item) { const QString text = item->property("text").toString(); failed = failed || (text.startsWith("A request failed on ") && text.endsWith(". It was too long.")); });
        QVERIFY(failed);
    }

    void theKeyboardTakesThePageAlong() {
        open("ready", 1080, 500);
        for (int i = 0; i < 24; ++i) {
            QTest::keyClick(window, Qt::Key_Tab);
            QTest::qWait(5);
            QQuickItem *here = window->activeFocusItem();
            QVERIFY(here);
            const QRectF at = here->mapRectToScene(QRectF(0, 0, here->width(), here->height()));
            QVERIFY2(at.top() >= -0.5 && at.bottom() <= window->height() + 0.5, qPrintable(QString("%1: %2 to %3").arg(i).arg(at.top()).arg(at.bottom())));
        }
        QQuickItem *flick = nullptr;
        each(window->contentItem(), [&](QQuickItem *item) { if (item->property("contentY").isValid() && item->width() > 500) flick = item; });
        QVERIFY(flick);
        const double most = flick->property("contentHeight").toDouble() - flick->height();
        QTest::keyClick(window, Qt::Key_Home);
        QCOMPARE(flick->property("contentY").toDouble(), 0.0);
        QTest::keyClick(window, Qt::Key_PageDown);
        QVERIFY(flick->property("contentY").toDouble() > 100);
        QTest::keyClick(window, Qt::Key_End);
        QCOMPARE(flick->property("contentY").toDouble(), most);
    }

    void aProblemIsSaidOnce() {
        open("taken", 1080, 820);                       // there is a card with a trouble already
        kite->error = "Something else is wrong.";
        kite->value = {{"shown", false}};
        click("Load");
        QCOMPARE(window->property("said").toString(), kite->error);
        window->setProperty("said", "");
        kite->value = {{"shown", true}};
        click("Load");
        QCOMPARE(window->property("said").toString(), "");
    }

    void aWrongFolderStaysInItsField() {
        open("ready", 1080, 1600);
        window->setProperty("open", "settings");
        QTest::qWait(30);
        QQuickItem *field = nullptr;
        each(window->contentItem(), [&](QQuickItem *item) { if (item->property("placeholderText").isValid()) field = item; });
        QVERIFY(field);
        field->setProperty("text", "/nope");
        kite->error = "There is no such folder.";
        click("Add");
        QCOMPARE(field->property("text").toString(), "/nope");
        QCOMPARE(window->property("said").toString(), kite->error);
        kite->error = "";
        click("Add");
        QCOMPARE(field->property("text").toString(), "");
    }

    void theMenuOfANarrowWindow() {
        open("ready", 420, 700);
        click("Dory 2.0");
        QObject *menu = nullptr;
        for (QObject *one : window->findChildren<QObject *>())
            if (one->inherits("QQuickPopup") && one->property("modal").toBool())
                menu = one;
        QVERIFY(menu && menu->property("opened").toBool());
        QMetaObject::invokeMethod(window, "show_", Q_ARG(QString, shown()));    // the one that is open already
        QTest::qWait(30);
        QVERIFY(!menu->property("opened").toBool());
    }
};

QTEST_MAIN(Window)
#include "test.moc"
