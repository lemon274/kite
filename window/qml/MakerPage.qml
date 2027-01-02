import QtQuick
import QtQuick.Layouts

// What a model's page says of one that makes things: how long it takes, what it needs, and its few choices.
ColumnLayout {
    id: page
    property var model: ({})
    property bool there: false
    property bool more: false
    readonly property string makes: model.makes ?? ""
    readonly property bool hears: makes === "transcript"
    readonly property var fit: model.fit ?? null
    readonly property var engine: (model.settings ?? []).find(one => one.key === "engine") ?? null
    readonly property var settings: kite.state.settings ?? ({})
    spacing: 20

    component Figure: ColumnLayout {
        id: number
        property string title
        property var value: ["–", ""]
        property string note
        property color tone: Look.faint
        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        spacing: 6
        Words { Layout.fillWidth: true; text: number.title; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.soft }
        Row {
            spacing: 6
            Words { id: figure; text: number.value[0]; font.pixelSize: 28; font.letterSpacing: -0.5; weight: 600; optical: 28; figures: true }
            Words { anchors.baseline: figure.baseline; text: number.value[1]; color: Look.soft }
        }
        Words { Layout.fillWidth: true; text: number.note; wrapMode: Text.Wrap; font.pixelSize: 13; lineHeight: 1.15; color: number.tone }
    }
    Card {
        GridLayout {
            Layout.fillWidth: true
            columns: 2
            uniformCellWidths: true
            columnSpacing: 24
            Figure {
                title: page.makes === "image" ? "A picture takes" : page.hears ? "A minute of speech takes" : "A minute of music takes"
                value: page.model.each > 0 ? Say.wait(page.model.each) : ["–", ""]
                note: page.model.each > 0 ? "On this PC" + (page.makes === "image" ? ", at " + (page.model.likes?.[0] ?? "").replace("x", " × ") : "") : page.hears ? "Shown once it has written something down" : "Shown once it has made one"
            }
            Figure {
                readonly property real bytes: page.there && page.model.on_card > 0 ? page.model.on_card : page.model.on_processor ? page.fit?.memory ?? 0 : page.fit?.card ?? page.model.need?.least ?? 0
                title: page.model.on_processor ? "Normal memory" : page.there ? "On the card" : "Needs of the card"
                value: bytes > 0 ? [(bytes / 1073741824).toFixed(1), "GB"] : ["–", ""]
                note: page.there ? "" : !page.fit ? "" : page.fit.text + (page.fit.level === "fits" || page.model.on_processor ? "" : " " + page.fit.more)
                tone: !page.fit || page.fit.level === "fits" ? Look.faint : page.fit.level === "large" ? Look.bad : Look.warn
            }
        }
    }

    Connect { visible: !win.roomy; here: !page.model.error; name: page.model.name ?? ""; makes: page.makes }

    Card {
        title: "Settings"
        spacing: 20
        SettingRow { visible: !!page.engine; Layout.fillWidth: true; setting: page.engine ?? ({}); modelId: page.model.id ?? ""; loaded: page.there }
        KiteChoice { visible: page.hears; key: "listen"; title: "Speech to text runs"; note: "On the processor it never makes a chat or a picture wait. The card is quicker, and Kite only uses it when it has room." }
        KiteChoice { visible: !page.hears; key: "after"; title: "After a picture or music"; note: "A language model that made room can come back at once. Otherwise this one stays, so the next picture or song begins sooner. Apps can change this too." }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Look.line }
        Words {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font.pixelSize: 13
            lineHeight: 1.15
            color: Look.faint
            text: page.hears ? "It understands " + languages(page.model.languages ?? []) + "."
                : page.makes === "image" ? "It makes pictures of up to " + ((page.model.most ?? 0) / 1e6).toFixed(0) + " million pixels" + (page.model.edits > 0 ? ", and changes pictures an app sends along, up to " + page.model.edits + " at once." : ". It can't change a picture.")
                : "It makes up to " + Math.round((page.model.most ?? 0) / 60) + " minutes at once" + (page.model.lyrics === "needed" ? ", and only songs with words, so it needs lyrics." : ", with words or without.")
            function languages(codes: var): string {
                if (!codes.length)
                    return "many languages";
                const names = codes.map(code => Say.language(code));
                return names.length > 16 ? names.slice(0, 15).join(", ") + " and " + (names.length - 15) + " more" : Say.both(names);
            }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 14
            Words { width: Math.min(implicitWidth, parent.width); wrapMode: Text.Wrap; text: "Licence: " + (page.model.licence || "not known"); font.pixelSize: 13; color: Look.soft }
            Link { visible: !!page.model.address; text: "Read it"; onClicked: kite.openOutside(page.model.address) }
            Link { visible: (page.model.credit ?? []).length > 1; text: "Made with " + (page.model.credit?.[0] ?? ""); onClicked: kite.openOutside(page.model.credit[1]) }
        }
        Link { text: page.more ? "Hide advanced" : "Advanced"; onClicked: page.more = !page.more }
        ColumnLayout {
            visible: page.more
            Layout.fillWidth: true
            spacing: 10
            Words {
                Layout.fillWidth: true
                wrapMode: Text.WrapAnywhere
                font.pixelSize: 13
                color: Look.faint
                text: (page.model.file ?? "") + (page.model.engine?.title ? "\nRuns on " + page.model.engine.title + " " + (page.model.engine.version ?? "") : "")
            }
            Btn { kind: "danger"; text: "Remove from this PC, frees up to " + (page.model.text ?? ""); hint: "What another model needs too stays"; onClicked: win.ask({ "do": "remove", "model": page.model.id }) }
        }
    }
}
