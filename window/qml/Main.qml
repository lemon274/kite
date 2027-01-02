import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

T.ApplicationWindow {
    id: win
    width: 1080
    height: 820
    minimumWidth: 380
    minimumHeight: 420
    visible: true
    title: "Kite"
    color: Look.ground

    property string open: ""      // what the user chose to see
    property string awaited: ""   // the file of a model on its way, to show once it is here
    property string kept: ""      // the model in view after the download to follow went away
    property real scrolled: 0
    property string said: ""
    // What models are for. Everything in the window is in this order.
    readonly property alias kinds: sorts.list
    Stable {
        id: sorts
        from: [{ "key": "", "title": "Language" }, { "key": "image", "title": "Pictures" }, { "key": "music", "title": "Music" }, { "key": "transcript", "title": "Speech to text" }]
            .filter(one => !one.key || (kite.state.studio?.[one.key] ?? []).length || (kite.state.models ?? []).some(model => model.makes === one.key))
    }
    property string adding: ""    // the kind to choose from on the page for adding one
    readonly property var models: [].concat(...kinds.map(kind => (kite.state.models ?? []).filter(one => (one.makes ?? "") === kind.key)))
    readonly property alias roomy: content.wide
    readonly property var coming: kite.state.getting ?? []
    readonly property alias modelIds: ids.list
    readonly property alias gettingIds: gets.list
    Stable { id: ids; from: win.models.map(one => one.id) }
    Stable { id: gets; from: win.coming.map(one => one.id) }

    function model(id: string): var { return models.find(one => one.id === id) ?? {}; }
    function getting_(id: string): var { return coming.find(one => one.id === id) ?? {}; }
    readonly property string shown: {
        if (open === "add" || open === "settings")
            return open;
        if (open.startsWith("getting:")) {
            if (coming.some(one => "getting:" + one.id === open))
                return open;
            const here = models.find(one => one.file === awaited);
            if (here)
                return here.id;
            if (models.some(one => one.id === kept))
                return kept;
        } else if (models.some(one => one.id === open)) {
            return open;
        }
        const busy = models.find(one => one.state !== "off");
        return busy ? busy.id : models.length ? models[0].id : coming.length ? "getting:" + coming[0].id : "add";
    }
    readonly property string kind: shown === "add" || shown === "settings" ? shown : shown.startsWith("getting:") ? "getting" : "model"
    onShownChanged: { flick.contentY = 0; menu.close(); Qt.callLater(hold); }

    // A model stays in view, also when it leaves the card and another is in use.
    // While a download is followed, `open` has to go on naming it.
    function hold(): void {
        if (kind === "model" && open.startsWith("getting:"))
            kept = shown;
        else if (kind === "model" && open !== shown)
            open = shown;
    }
    function show_(what: string): void { menu.close(); open = what; if (what.startsWith("getting:")) { kept = ""; awaited = getting_(what.slice(8)).file ?? ""; } }
    function add(makes: string): void { adding = makes; show_("add"); }
    function follow(id: string, file: string): void { kept = ""; awaited = file; open = "getting:" + id; }
    function say(text: string): void { said = text; quiet.restart(); }
    // Problems with a card of their own are "shown"; the rest is said at the foot.
    function ask(wish: var, done: var): void {
        kite.ask(wish, (value, error) => {
            if (error && !value?.shown)
                say(error);
            if (!error && done)
                done(value);
        });
    }
    function load(id: string): void { ask({ "do": "load", "model": id }); }
    function act(wish: var): void {
        const plain = Object.assign({}, wish);
        delete plain.label;
        ask(plain);
    }
    function step(by: int): void {
        const at = modelIds.indexOf(shown) + by;
        if (at >= 0 && at < modelIds.length)
            open = modelIds[at];
    }
    Timer { id: quiet; interval: 9000; onTriggered: win.said = "" }

    // With the keyboard, what is chosen has to be in sight. A click never moves the page.
    onActiveFocusItemChanged: {
        const item = activeFocusItem;
        let up = item;
        while (up && up !== columns)
            up = up.parent;
        // A button that is off while it is at work leaves the focus to the whole page, and that is nothing to go to.
        if (!up || item.visualFocus === false || !item.activeFocusOnTab)
            return;
        const y = item.mapToItem(columns, 0, 0).y + columns.y;
        if (y < flick.contentY + 20)
            scroll(y - 40 - flick.contentY);
        else if (y + item.height > flick.contentY + flick.height - 20)
            scroll(y + item.height + 40 - flick.height - flick.contentY);
    }
    function scroll(by: real): void { flick.contentY = Math.max(0, Math.min(flick.contentHeight - flick.height, flick.contentY + by)); }

    // What a click brought may be further down than the window goes.
    function reveal(item: Item): void {
        glide.to = Math.max(0, Math.min(flick.contentHeight - flick.height, flick.contentY + item.mapToItem(flick, 0, 0).y - 20));
        glide.restart();
    }
    NumberAnimation { id: glide; target: flick; property: "contentY"; duration: 220; easing.type: Easing.OutCubic }

    readonly property bool typing: !!activeFocusItem && "cursorPosition" in activeFocusItem
    Shortcut { sequence: "PgUp"; enabled: !win.typing; onActivated: win.scroll(60 - flick.height) }
    Shortcut { sequence: "PgDown"; enabled: !win.typing; onActivated: win.scroll(flick.height - 60) }
    Shortcut { sequence: "Home"; enabled: !win.typing; onActivated: win.scroll(-1e6) }
    Shortcut { sequence: "End"; enabled: !win.typing; onActivated: win.scroll(1e6) }
    Shortcut { sequence: "Shift+Escape"; onActivated: win.ask({ "do": "unload" }) }
    Shortcut { sequence: "Ctrl+Return"; onActivated: if (win.kind === "model") win.load(win.shown) }
    Shortcut { sequence: "Up"; enabled: !win.typing; onActivated: win.step(-1) }
    Shortcut { sequence: "Down"; enabled: !win.typing; onActivated: win.step(1) }
    Shortcut { sequence: "N"; enabled: !win.typing; onActivated: { win.open = "add"; pageLoader.item.start(); } }
    Shortcut { sequence: "Ctrl+Q"; onActivated: win.close() }
    Shortcut { sequences: ["Ctrl++", "Ctrl+="]; onActivated: kite.larger(1) }
    Shortcut { sequence: "Ctrl+-"; onActivated: kite.larger(-1) }
    Shortcut { sequence: "Ctrl+0"; onActivated: kite.larger(0) }

    MouseArea { anchors.fill: parent; onPressed: nowhere.forceActiveFocus() }

    Item {
        id: content
        width: win.width / kite.zoom
        height: win.height / kite.zoom
        scale: kite.zoom
        transformOrigin: Item.TopLeft
        readonly property bool narrow: width < 760
        readonly property bool wide: width >= 1500
        readonly property real beginning: Math.round((width - 1500) / 2)
        Item { id: nowhere; focus: true }

        // Narrow: the list is behind the name at the top.
        Rectangle {
            id: top
            visible: content.narrow && kite.ready
            width: parent.width
            height: visible ? 52 : 0
            color: Look.side
            Btn {
                x: 8
                y: 7
                width: Math.min(implicitWidth, content.width - 100)
                kind: "quiet"
                mark: "down"
                text: win.kind === "model" ? win.model(win.shown).title ?? "Kite" : win.kind === "getting" ? win.getting_(win.shown.slice(8)).title ?? "Kite" : "Kite"
                onClicked: menu.open()
            }
            Row {
                y: 7
                anchors.right: parent.right
                anchors.rightMargin: 8
                Btn { kind: "quiet"; mark: "plus"; hint: "Add a model"; onClicked: win.show_("add") }
                Btn { kind: "quiet"; mark: "gear"; hint: "Settings"; onClicked: win.show_("settings") }
            }
        }
        T.Popup {
            id: menu
            x: 0
            y: 0
            width: Math.min(300, content.width - 40)
            height: content.height
            scale: kite.zoom          // it isn't inside the enlarged content
            transformOrigin: T.Popup.TopLeft
            modal: true
            focus: true
            closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
            T.Overlay.modal: Rectangle { color: "#99000000" }
            contentItem: Side {}
        }
        Side {
            id: side
            visible: !content.narrow && kite.ready
            loose: content.wide
            x: loose ? content.beginning : 0
            y: loose ? 34 : 0
            width: loose ? 250 : 236
            height: loose ? Math.min(content.height - 68, Math.max(implicitHeight, 420)) : content.height
        }

        Flickable {
            id: flick
            readonly property real margin: content.narrow ? 20 : 38
            visible: kite.ready
            x: content.wide ? content.beginning + 270 : content.narrow ? 0 : side.width
            y: top.height
            width: content.wide ? 1230 : content.width - x
            height: content.height - y
            contentHeight: columns.height + (content.narrow ? 44 : 72)
            contentY: win.scrolled
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            T.ScrollBar.vertical: Bar { parent: content; x: content.width - width; y: flick.y; height: flick.height }
            RowLayout {
                id: columns
                readonly property real most: 860
                x: content.wide ? 0 : Math.max(flick.margin, Math.round((flick.width - most) / 2))
                y: content.narrow ? 22 : 34
                width: content.wide ? parent.width : Math.min(most, flick.width - 2 * flick.margin)
                spacing: 20
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    spacing: 20
                    // What belongs to no model in particular is said on every page but a model's, which shows it itself.
                    Repeater {
                        model: win.kind === "model" ? [] : (kite.state.troubles ?? []).filter(one => one.model === "")
                        Trouble { required property var modelData; trouble: modelData }
                    }
                    Loader {
                        id: pageLoader
                        Layout.fillWidth: true
                        sourceComponent: win.kind === "add" ? addPage : win.kind === "settings" ? settingsPage : win.kind === "getting" ? gettingPage : modelPage
                    }
                    Repeater {
                        model: win.kind === "model" ? kite.state.notes ?? [] : []
                        RowLayout {
                            id: note
                            required property var modelData
                            Layout.fillWidth: true
                            Words { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.soft; text: note.modelData.text }
                            Btn { visible: !!note.modelData.origin; text: "Allow it"; onClicked: win.ask({ "do": "change", "key": "origin_add", "value": note.modelData.origin }) }
                            Btn { kind: "quiet"; mark: "close"; hint: "Hide this"; onClicked: win.ask({ "do": "dismiss", "note": note.modelData.key }) }
                        }
                    }
                }
                ColumnLayout {
                    // A second size gets a name of its own once it is here; the first one's would lead to the wrong model.
                    visible: content.wide && (win.kind === "model" || win.kind === "getting" && !win.models.some(one => one.name === win.getting_(win.shown.slice(8)).name && one.file !== win.getting_(win.shown.slice(8)).file))
                    Layout.preferredWidth: 400
                    Layout.maximumWidth: 400
                    Layout.alignment: Qt.AlignTop
                    Connect {
                        here: win.kind === "model" && !win.model(win.shown).error
                        name: win.kind === "model" ? win.model(win.shown).name ?? "" : win.getting_(win.shown.slice(8)).name ?? ""
                        choices: win.kind === "model" ? (win.model(win.shown).settings ?? []).find(one => one.names) ?? null : null
                        makes: (win.kind === "model" ? win.model(win.shown).makes : win.getting_(win.shown.slice(8)).makes) ?? ""
                    }
                }
            }
        }
        Component { id: modelPage; ModelPage { model: win.model(win.shown); wide: content.wide } }
        Component { id: gettingPage; GettingPage { one: win.getting_(win.shown.slice(8)); wide: content.wide } }
        Component { id: addPage; AddPage { wide: content.wide; makes: win.adding } }
        Component { id: settingsPage; SettingsPage { wide: content.wide } }

        // The service starts within a moment; only a longer wait is worth a word.
        Column {
            id: waiting
            property int time: 0
            Timer { running: !kite.ready; repeat: true; interval: 500; onTriggered: waiting.time++; onRunningChanged: if (!running) waiting.time = 0 }
            anchors.centerIn: parent
            width: Math.min(520, parent.width - 48)
            visible: !kite.ready && time > 2
            spacing: 10
            Title { width: parent.width; text: waiting.time > 20 ? "Kite's service doesn't start" : "Starting Kite" }
            Words { width: parent.width; visible: waiting.time > 20; wrapMode: Text.Wrap; color: Look.soft; text: "Look at it in a terminal with: systemctl --user status kite" }
        }

        // Said once, at the foot: a removed model that can come back, or a problem.
        Column {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 20
            width: Math.min(560, parent.width - 40)
            spacing: 8
            component Notice: Rectangle {
                id: notice
                property string text
                property string action
                signal pressed()
                width: parent.width
                height: Math.max(52, words.implicitHeight + 28)
                radius: Look.round
                color: Look.hover
                border.width: 1
                border.color: Look.edge
                Words { id: words; x: 18; width: parent.width - 36 - button.width; anchors.verticalCenter: parent.verticalCenter; text: notice.text; wrapMode: Text.Wrap }
                Btn { id: button; anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; kind: notice.action ? "plain" : "quiet"; mark: notice.action ? "" : "close"; text: notice.action; onClicked: notice.pressed() }
            }
            Repeater {
                model: kite.state.removed ?? []
                Notice { required property var modelData; text: modelData.title + " is removed."; action: "Undo"; onPressed: kite.ask({ "do": "undo", "removed": modelData.id }) }
            }
            Notice { visible: win.said !== ""; text: win.said; onPressed: win.said = "" }
        }
    }
}
