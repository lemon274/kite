import QtQuick
import QtQuick.Layouts

// The first screen, and the one for adding a model.
ColumnLayout {
    id: page
    property bool wide: false
    property string makes: ""   // the kind of model to choose from
    onMakesChanged: { found = null; problem = ""; }
    readonly property var offers: makes ? kite.state.studio?.[makes] ?? [] : kite.state.suggestions ?? []
    property var found: null    // what a link or name led to
    property int size: 0
    property bool all: false    // every size, not only the ones worth reading about
    property string busy: ""
    property string problem: ""
    readonly property var disk: kite.state.disk ?? null
    function fits(bytes: real): bool { return !disk || bytes <= disk.room; }
    // Whether it fits this PC, as Kite reckoned it: how that sounds, and how it looks.
    function tone(fit: var): color { return !fit ? Look.faint : fit.level === "fits" ? Look.good : fit.level === "large" ? Look.bad : Look.warn; }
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
            all = text.endsWith(":all");
            size = value.best ?? 0;
            if (value.sizes)
                settled.restart();
        });
    }
    Timer { id: settled; interval: 30; onTriggered: win.reveal(result) }       // once it has its place on the page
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
    Choice {
        visible: win.kinds.length > 1
        room: page.width
        options: win.kinds.map(one => ({ "label": one.title, "value": one.key }))
        value: page.makes
        onPicked: value => win.adding = value
    }
    Words {
        visible: text !== ""
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Look.soft
        lineHeight: 1.15
        text: ({ "image": "Apps send a few words and get a picture back. The best one that fits this PC is marked.",
                 "music": "Apps send a few words, and lyrics if they like, and get a song back. The best one that fits this PC is marked.",
                 "transcript": "Apps send a recording and get back what is said in it. These run on the processor, so your card stays free for the others." })[page.makes] ?? ""
    }
    Words {
        // What this PC is good for, whatever is open now. Each size says by itself whether it fits at this moment.
        readonly property var most: kite.state.largest ?? null
        function upTo(one: var): string { return Math.round(one.bytes / 1073741824) + " GB, about " + one.scale + "B"; }
        visible: !!most && !page.makes
        Layout.fillWidth: true
        Layout.topMargin: -12
        wrapMode: Text.Wrap
        color: Look.soft
        figures: true
        lineHeight: 1.15
        text: !most ? "" : "Your " + (kite.state.card?.name || "card") + " can run models of up to " + upTo(most.whole) + "."
            + (most.experts ? " With your " + Math.round((kite.state.memory?.total ?? 0) / 1073741824) + " GB of memory, a mixture of experts can be up to " + upTo(most.experts) + "." : "")
    }
    Words { visible: !!page.disk; Layout.fillWidth: true; Layout.topMargin: -12; wrapMode: Text.Wrap; color: Look.soft; figures: true; text: page.disk ? "The disk has room for " + Say.size(page.disk.room) + " of models." : "" }
    Words { visible: page.problem !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Look.warn; text: page.problem }

    GridLayout {
        Layout.fillWidth: true
        columns: page.width >= 600 ? 2 : 1
        columnSpacing: 12
        rowSpacing: 12
        uniformCellWidths: true
        Stable { id: names; from: page.offers.map(one => one.name) }
        Repeater {
            model: names.list
            Card {
                id: tile
                required property string modelData
                readonly property var one: page.offers.find(one => one.name === modelData) ?? ({ "sizes": [] })
                readonly property var first: one.sizes[one.best ?? 0] ?? ({})
                readonly property var here: win.models.find(model => model.name.split(":")[0] === one.name) ?? null
                readonly property var coming: win.coming.find(other => other.name === one.name) ?? null
                Layout.fillHeight: true
                spacing: 6
                Words { visible: !!tile.one.advised; text: "Best for this PC"; font.pixelSize: 12; weight: 600; color: Look.good }
                Words { Layout.fillWidth: true; wrapMode: Text.Wrap; text: tile.one.title ?? ""; font.pixelSize: 20; weight: 600; optical: 20 }
                Words { Layout.fillWidth: true; text: (tile.one.about ?? "") + (page.makes ? ". By " : ", by ") + (tile.one.by ?? "") + "."; wrapMode: Text.Wrap; color: Look.soft; lineHeight: 1.1 }
                Words { visible: text !== ""; Layout.fillWidth: true; text: tile.one.warning ?? ""; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.warn; lineHeight: 1.15 }
                Words {
                    Layout.fillWidth: true
                    Layout.topMargin: 2
                    wrapMode: Text.Wrap
                    font.pixelSize: 13
                    color: Look.faint
                    text: tile.one.have ? "On this PC." : tile.coming ? "On its way." : tile.first.title + (tile.first.quant ? " (" + tile.first.quant + ")" : "") + ", a download of " + tile.first.text + "."
                }
                Words {
                    readonly property bool full: !page.fits(tile.first.bytes ?? 0)
                    readonly property var fit: tile.first.fit ?? null
                    visible: text !== "" && !tile.one.have && !tile.coming
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    font.pixelSize: 13
                    lineHeight: 1.15
                    color: full && fit?.level !== "large" || !fit && tile.first.over > 0 ? Look.warn : page.tone(fit)
                    text: page.makes && fit?.level === "large" ? fit.text + " " + fit.more : full ? "The disk has no room for it." : fit ? fit.text : tile.first.over > 0 ? Say.size(tile.first.over) + " more than is free on the card now. That part runs from normal memory, so it writes slower." : ""
                }
                RowLayout {
                    visible: !!tile.one.licence
                    Layout.fillWidth: true
                    spacing: 12
                    Words { text: "Licence: " + (tile.one.licence ?? ""); font.pixelSize: 13; color: Look.faint }
                    Link { visible: !!tile.one.address && (tile.one.credit ?? []).length < 2; Layout.topMargin: 4; text: "Read it"; onClicked: kite.openOutside(tile.one.address) }
                    Link { visible: (tile.one.credit ?? []).length > 1; Layout.topMargin: 4; text: tile.one.credit?.[0] ?? ""; onClicked: kite.openOutside(tile.one.credit[1]) }
                    Item { Layout.fillWidth: true }
                }
                Item { Layout.fillHeight: true }
                Row {
                    Layout.topMargin: 8
                    spacing: 8
                    Btn { visible: !tile.one.have && !!tile.coming; text: "Show it"; onClicked: win.show_("getting:" + tile.coming.id) }
                    Btn { visible: !!tile.one.have && !!tile.here; text: "Open"; onClicked: win.show_(tile.here.id) }
                    Btn { visible: !tile.one.have && !tile.coming; kind: page.makes && ["large", "slow"].includes(tile.first.fit?.level) ? "plain" : "strong"; text: page.makes && tile.first.fit?.level === "large" ? "Get it anyway" : "Get it"; enabled: !page.busy; onClicked: page.look(tile.one.name, value => page.get(value, value.best)) }
                    Btn { text: tile.one.have ? "Get another size" : "Other sizes"; enabled: !page.busy; onClicked: page.look(tile.one.name, null) }
                }
            }
        }
    }

    Card {
        visible: !page.makes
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
        readonly property var sizes: page.found?.sizes ?? []
        readonly property bool oneRepo: sizes.every(one => one.from === sizes[0].from)
        spacing: 4
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: -8
            Layout.rightMargin: -8
            Words { Layout.fillWidth: true; wrapMode: Text.Wrap; text: page.found?.title ? page.found.title + ", by " + page.found.by : ""; font.pixelSize: 20; weight: 600; optical: 20 }
            Btn { kind: "quiet"; mark: "close"; hint: "Close"; onClicked: page.found = null }
        }
        Words { visible: text !== ""; Layout.fillWidth: true; Layout.bottomMargin: 6; wrapMode: Text.Wrap; color: Look.warn; text: page.found?.warning ?? "" }
        Words { visible: text !== ""; Layout.fillWidth: true; Layout.bottomMargin: 6; wrapMode: Text.Wrap; color: Look.soft; text: page.found?.mixture ?? "" }
        Words { visible: !!page.found?.missing; Layout.fillWidth: true; Layout.bottomMargin: 6; wrapMode: Text.Wrap; color: Look.warn; text: "There is no " + (page.found?.missing ?? "") + " of it. These are there:" }
        Repeater {
            model: result.sizes
            Rectangle {
                id: line
                visible: modelData.main || page.all || index === page.size
                required property var modelData
                required property int index
                readonly property bool taken: index === page.size
                readonly property var fit: modelData.fit ?? null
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
                    width: getIt.x - x - 16
                    spacing: 3
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        Words { text: line.modelData.title; weight: 540 }
                        Code { visible: text !== "" && text !== line.modelData.title; text: line.modelData.quant ?? ""; font.pixelSize: 13; color: Look.soft }
                        Item { Layout.fillWidth: true }
                        Words { text: line.modelData.text + " download"; color: Look.soft; figures: true }
                    }
                    Words { Layout.fillWidth: true; visible: text !== ""; text: line.fit?.text ?? line.modelData.note; color: page.tone(line.fit); wrapMode: Text.Wrap }
                    // What more there is to know is only said of the one that is chosen.
                    Words { Layout.fillWidth: true; visible: line.taken && text !== ""; text: line.fit ? [line.modelData.note ? line.modelData.note + "." : "", line.fit.more].filter(part => part).join(" ") : ""; font.pixelSize: 13; lineHeight: 1.15; color: Look.soft; wrapMode: Text.Wrap }
                    Code { Layout.fillWidth: true; visible: line.taken && !!line.modelData.from; text: (result.oneRepo ? "" : line.modelData.from + "/") + line.modelData.file.split("/").pop() + (line.modelData.bits_each > 0 ? ", " + line.modelData.bits_each + " bits a weight" : ""); font.pixelSize: 12; color: Look.faint; wrapMode: Text.WrapAnywhere }
                    Words { Layout.fillWidth: true; visible: !page.fits(line.modelData.all ?? 0); text: "The disk has no room for it."; font.pixelSize: 13; color: Look.warn; wrapMode: Text.Wrap }
                }
                // Its own button, so nobody has to go past twenty others for it. Its place is always kept.
                Btn {
                    id: getIt
                    readonly property bool offered: line.taken || over.hovered || activeFocus
                    x: parent.width - width - 12
                    y: Math.max(8, Math.min(12, (parent.height - height) / 2))
                    kind: line.taken ? "strong" : "plain"
                    text: "Get it"
                    enabled: offered && !page.busy
                    opacity: !offered ? 0 : enabled ? 1 : 0.45
                    onClicked: page.get(page.found, line.index)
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
            visible: !!page.found?.name && !page.found?.makes && !!result.sizes[0]?.from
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
            text: result.sizes.some(one => one.fit?.context > 0) ? "Context is how much of a chat or a text it can keep in mind. 32K is about 50 pages." : ""
        }
        Words { visible: !!page.found?.engine; Layout.fillWidth: true; Layout.topMargin: 8; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.soft; text: page.found?.engine ?? "" }
    }
}
