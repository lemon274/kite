import QtQuick
import QtQuick.Layouts

// A model on its way here.
ColumnLayout {
    id: page
    property var one: ({})
    property bool wide: false
    readonly property var engine: one.engine ?? null
    readonly property bool files: (one.total ?? 0) > 0
    readonly property bool still: !!one.error || !!one.paused     // nothing moves
    spacing: 20

    GridLayout {
        Layout.fillWidth: true
        columns: page.width >= 560 ? 2 : 1
        columnSpacing: 24
        rowSpacing: 16
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6
            Title { Layout.fillWidth: true; text: page.one.title ?? "" }
            Words {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                color: Look.soft
                figures: true
                text: page.one.error ? "It isn't ready." : page.one.paused ? "Paused." : "Getting it ready" + (page.one.left ? ", about " + Say.lasting(Math.max(60, page.one.left)) + " left." : ".") + " Keep Kite open until then. If you close it, it goes on when you open it again."
            }
        }
        Row {
            Layout.alignment: Qt.AlignTop
            spacing: 8
            Btn { visible: !page.one.error && !page.one.paused && page.files; text: "Pause"; onClicked: win.ask({ "do": "pause", "getting": page.one.id }) }
            Btn { visible: !!page.one.error || !!page.one.paused; kind: "strong"; text: page.one.error ? "Try again" : "Go on"; onClicked: win.ask({ "do": "resume", "getting": page.one.id }) }
            Btn { text: "Cancel"; onClicked: win.ask({ "do": "cancel", "getting": page.one.id }) }
        }
    }
    Trouble { visible: !!page.one.error; trouble: ({ "title": "Something went wrong", "text": page.one.error ?? "", "detail": page.one.detail ?? "" }) }

    component Step: ColumnLayout {
        id: step
        property string title
        property string note
        property real part: 0
        property bool done: false
        Layout.fillWidth: true
        spacing: 9
        RowLayout {
            Layout.fillWidth: true
            Words { Layout.fillWidth: true; text: step.title; weight: 540 }
            Mark { visible: step.done; shape: "check"; color: Look.good }
            Words { visible: !step.done; text: step.note; font.pixelSize: 13; color: Look.soft; figures: true }
        }
        Rectangle {
            visible: !step.done
            Layout.fillWidth: true
            implicitHeight: 6
            radius: 3
            color: Look.raised
            Rectangle { width: parent.width * Math.min(1, step.part); height: 6; radius: 3; color: page.still ? Look.others : Look.accent; visible: width > 2; Behavior on width { NumberAnimation { duration: 300 } } }
        }
    }
    Card {
        spacing: 20
        Code { Layout.fillWidth: true; visible: page.files && !!page.one.file; text: (page.one.file ?? "").split(/[\\/]/).slice(-3).join("/"); font.pixelSize: 12; color: Look.faint; wrapMode: Text.WrapAnywhere }
        Step {
            visible: page.files
            title: "The model"
            done: page.one.what === "here"
            part: (page.one.done ?? 0) / Math.max(1, page.one.total ?? 1)
            note: page.still ? Say.size(page.one.done ?? 0) + " of " + Say.size(page.one.total ?? 0) + ", stopped"
                : page.one.what === "checking" ? "Checking that it arrived whole"
                : page.one.what === "waiting" ? "The connection is gone. It goes on by itself."
                : [Say.size(page.one.done ?? 0) + " of " + Say.size(page.one.total ?? 0), page.one.rate > 0 ? Math.round(page.one.rate / 1048576) + " MB/s" : ""].filter(part => part).join(", ")
        }
        Step {
            visible: !!page.engine
            title: page.engine?.step === "waiting" ? "Its engine" : page.engine?.step === "engine" ? (page.engine.title || "Its engine") + ", which runs it" : page.engine?.step === "here" || page.still ? "Its engine" : "Building its engine"
            done: page.engine?.step === "here"
            part: (page.engine?.done ?? 0) / Math.max(1, page.engine?.total ?? 1)
            note: page.still ? "Stopped" : page.engine?.step === "waiting" ? "The connection is gone. It goes on by itself." : page.engine?.step === "engine" ? Say.size(page.engine.done) + " of " + Say.size(page.engine.total) : (page.engine?.done ?? 0) + " %"
        }
        Words {
            visible: !!page.engine && page.engine.step === "building" && !page.still
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font.pixelSize: 13
            color: Look.faint
            text: "This model needs its maker's own version of llama.cpp, which Kite makes on this PC. That happens once."
        }
    }
    // A second size gets a name of its own, which is only known when it is here.
    Connect { visible: !page.wide && !win.models.some(one => one.name === page.one.name && one.file !== page.one.file); name: page.one.name ?? ""; here: false; makes: page.one.makes ?? "" }
}
