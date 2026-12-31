import QtQuick
import QtQuick.Layouts

// The first screen, and the one for adding a model.
ColumnLayout {
    id: page
    property bool wide: false
    property var found: null    // what a link or name led to
    property int size: 0
    property bool all: false    // every size, not only the ones worth reading about
    property string busy: ""
    property string problem: ""
    readonly property var disk: kite.state.disk ?? null
    function fits(bytes: real): bool { return !disk || bytes <= disk.room; }
    spacing: 20

    function look(text: string, then: var): void {
        if (!text.trim() || busy)
            return;
        busy = text;
        problem = "";
        kite.ask({ "do": "look", "text": text }, (value, error) => {
            busy = "";
            problem = error;
            if (error)
                return;
            if (then)
                return then(value);
            found = value;
            all = false;
            size = value.best ?? 0;
        });
    }
    function get(from: var, size: int): void {
        busy = "get";
        kite.ask({ "do": "get", "repo": from.repo, "size": size, "file": from.sizes[size].file }, (value, error) => {
            busy = "";
            problem = error;
            if (!error) {
                found = null;
                field.text = "";
                win.follow(value.id, value.file);
            }
        });
    }
    // Its answer will never come when the service was restarted.
    Connections { target: kite; function onStateChanged(): void { if (!kite.ready) page.busy = ""; } }
    function start(): void { field.forceActiveFocus(); }

    Title { Layout.fillWidth: true; text: "What do you want to run?" }
    Words { visible: !!page.disk; Layout.fillWidth: true; Layout.topMargin: -12; wrapMode: Text.Wrap; color: Look.soft; figures: true; text: page.disk ? "The disk has room for " + Say.size(page.disk.room) + " of models." : "" }
    Words { visible: page.problem !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Look.warn; text: page.problem }

    GridLayout {
        Layout.fillWidth: true
        columns: page.width >= 600 ? 2 : 1
        columnSpacing: 12
        rowSpacing: 12
        uniformCellWidths: true
        Stable { id: names; from: (kite.state.suggestions ?? []).map(one => one.name) }
        Repeater {
            model: names.list
            Card {
                id: tile
                required property string modelData
                readonly property var one: (kite.state.suggestions ?? []).find(one => one.name === modelData) ?? ({ "sizes": [] })
                readonly property var first: one.sizes[one.best ?? 0] ?? ({})
                readonly property var here: win.models.find(model => model.name.split(":")[0] === one.name) ?? null
                readonly property var coming: win.coming.find(other => other.name === one.name) ?? null
                Layout.fillHeight: true
                spacing: 6
                Words { Layout.fillWidth: true; wrapMode: Text.Wrap; text: tile.one.title ?? ""; font.pixelSize: 20; weight: 600; optical: 20 }
                Words { Layout.fillWidth: true; text: (tile.one.about ?? "") + ", by " + (tile.one.by ?? "") + "."; wrapMode: Text.Wrap; color: Look.soft; lineHeight: 1.1 }
                Words {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    wrapMode: Text.Wrap
                    font.pixelSize: 13
                    lineHeight: 1.15
                    color: (tile.first.over > 0 || !page.fits(tile.first.bytes ?? 0)) && !tile.one.have && !tile.coming ? Look.warn : Look.faint
                    text: tile.one.have ? "On this PC." : tile.coming ? "On its way." : tile.first.title + (tile.first.quant ? " (" + tile.first.quant + "), " : ", ") + tile.first.text + ". " + (tile.first.note ? tile.first.note + ". " : "") + (!page.fits(tile.first.bytes ?? 0) ? "The disk has no room for it." : tile.first.over > 0 ? Say.size(tile.first.over) + " more than is free on the card now. That part runs from normal memory, so it writes slower." : tile.one.spread ? "" : "Fits on your card.")
                }
                Item { Layout.fillHeight: true }
                Row {
                    Layout.topMargin: 8
                    spacing: 8
                    Btn { visible: !tile.one.have && !!tile.coming; text: "Show it"; onClicked: win.show_("getting:" + tile.coming.id) }
                    Btn { visible: !!tile.one.have && !!tile.here; text: "Open"; onClicked: win.show_(tile.here.id) }
                    Btn { visible: !tile.one.have && !tile.coming; kind: "strong"; text: "Get it"; enabled: !page.busy; onClicked: page.look(tile.one.name, value => page.get(value, value.best)) }
                    Btn { text: tile.one.have ? "Get another size" : "Other sizes"; enabled: !page.busy; onClicked: page.look(tile.one.name, null) }
                }
            }
        }
    }

    Card {
        title: "Something else"
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Field { id: field; Layout.fillWidth: true; placeholderText: "Paste a Hugging Face link, or type a name"; onAccepted: page.look(text, null) }
            Btn { implicitHeight: 42; text: page.busy ? "Looking" : "Look"; enabled: !page.busy && field.text.trim() !== ""; onClicked: page.look(field.text, null) }
        }
        Repeater {
            model: page.found?.list ?? []
            ListRow {
                required property var modelData
                Layout.fillWidth: true
                bare: true
                text: modelData.repo
                note: Say.about(modelData.downloads ?? 0) + " downloads"
                onClicked: page.look(modelData.repo, null)
            }
        }
    }

    Card {
        id: result
        visible: !!page.found?.sizes
        title: visible ? page.found.title + ", by " + page.found.by : ""
        readonly property var sizes: page.found?.sizes ?? []
        readonly property bool oneRepo: sizes.every(one => one.from === sizes[0].from)
        readonly property real pictures: Math.max(0, ...sizes.map(one => one.pictures ?? 0))
        spacing: 4
        Words { visible: !!page.found?.missing; Layout.fillWidth: true; Layout.bottomMargin: 6; wrapMode: Text.Wrap; color: Look.warn; text: "There is no " + (page.found?.missing ?? "") + " of it. These are there:" }
        Repeater {
            model: result.sizes
            Rectangle {
                id: line
                visible: modelData.main || page.all || index === page.size
                required property var modelData
                required property int index
                readonly property bool taken: index === page.size
                Layout.fillWidth: true
                implicitHeight: texts.implicitHeight + 20
                radius: Look.tight
                color: taken ? Look.raised : over.hovered ? Look.under : "transparent"
                activeFocusOnTab: true
                Keys.onSpacePressed: page.size = index
                Keys.onReturnPressed: page.size = index
                Rectangle {
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    width: 16
                    height: 16
                    radius: 8
                    color: "transparent"
                    border.width: line.taken ? 5 : 1.5
                    border.color: line.taken ? Look.accent : Look.faint
                }
                ColumnLayout {
                    id: texts
                    x: 44
                    y: 10
                    width: parent.width - 58
                    spacing: 3
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Words { text: line.modelData.title; weight: 540 }
                        Code { visible: text !== "" && text !== line.modelData.title; text: line.modelData.quant ?? ""; font.pixelSize: 13; color: Look.soft }
                        Words { Layout.fillWidth: true; text: line.modelData.bits_each > 0 ? line.modelData.bits_each + " bits a weight" : ""; font.pixelSize: 13; color: Look.faint; figures: true; elide: Text.ElideRight }
                        Words { text: line.modelData.text; color: Look.soft; figures: true }
                    }
                    Words { Layout.fillWidth: true; visible: text !== ""; text: line.modelData.note; font.pixelSize: 13; color: Look.faint; wrapMode: Text.Wrap }
                    Code { Layout.fillWidth: true; visible: !!line.modelData.from; text: (result.oneRepo ? "" : line.modelData.from + "/") + line.modelData.file.split("/").pop(); font.pixelSize: 12; color: Look.faint; wrapMode: Text.WrapAnywhere }
                    Words { Layout.fillWidth: true; visible: !page.fits(line.modelData.all ?? 0); text: "The disk has no room for it."; font.pixelSize: 13; color: Look.warn; wrapMode: Text.Wrap }
                }
                Ring { inset: 0; visible: line.activeFocus }
                HoverHandler { id: over; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: page.size = line.index }
            }
        }
        Link {
            visible: !page.all && result.sizes.some(one => !one.main)
            Layout.topMargin: 4
            Layout.leftMargin: 14
            text: "Show all " + result.sizes.length + " sizes"
            onClicked: page.all = true
        }
        Link {
            // What is suggested are the few that suit most people. Its maker may have twenty.
            visible: !!page.found?.name && !!result.sizes[0]?.from
            Layout.topMargin: 4
            Layout.leftMargin: 14
            text: "Every size its maker has"
            onClicked: page.look(result.sizes[0].from + ":all", null)
        }
        Code { visible: result.oneRepo && !!result.sizes[0]?.from; Layout.fillWidth: true; Layout.topMargin: 8; Layout.leftMargin: 14; text: "huggingface.co/" + result.sizes[0]?.from; font.pixelSize: 12; color: Look.faint; wrapMode: Text.WrapAnywhere }
        Words {
            visible: text !== ""
            Layout.fillWidth: true
            Layout.topMargin: 8
            Layout.leftMargin: 14
            wrapMode: Text.Wrap
            font.pixelSize: 13
            lineHeight: 1.15
            color: Look.faint
            text: [result.sizes.some(one => one.bits_each > 0) ? "Models are mostly made with 16 bits a weight. Fewer make the file smaller and quicker, and the answers weaker." : "",
                result.pictures > 0 ? "The part for pictures, " + Say.size(result.pictures) + ", is counted in." : ""].filter(part => part).join(" ")
        }
        Words { visible: !!page.found?.engine; Layout.fillWidth: true; Layout.topMargin: 8; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.soft; text: page.found?.engine ?? "" }
        Row {
            Layout.topMargin: 10
            spacing: 8
            Btn { kind: "strong"; text: "Get it"; enabled: !page.busy; onClicked: page.get(page.found, page.size) }
            Btn { text: "Cancel"; onClicked: page.found = null }
        }
    }
}
