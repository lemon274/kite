import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// The models, and at its foot the memory of the card and of the PC.
Rectangle {
    id: side
    property bool loose: false // a card of its own, on a wide window
    color: loose ? Look.card : Look.side
    radius: loose ? Look.round : 0
    implicitHeight: list.implicitHeight + foot.implicitHeight + 60
    Flickable {
        id: flick
        x: 12
        y: 18
        width: parent.width - 24
        height: foot.y - y - 12
        contentHeight: list.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        T.ScrollBar.vertical: Bar { parent: side; x: side.width - width; y: flick.y; height: flick.height }
        ColumnLayout {
            id: list
            width: flick.width
            spacing: 2
            Words { Layout.leftMargin: 12; Layout.bottomMargin: 12; text: "Kite"; font.pixelSize: 17; weight: 640; optical: 17 }
            Repeater {
                model: win.modelIds
                ListRow {
                    required property string modelData
                    readonly property var one: win.model(modelData)
                    readonly property bool twin: win.models.filter(other => other.title === one.title).length > 1
                    Layout.fillWidth: true
                    text: one.title ?? ""
                    note: twin ? one.size ?? "" : one.scale ?? ""
                    dot: ["ready", "writing", "measuring"].includes(one.state) ? Look.good : one.state === "off" ? Look.edge : Look.accent
                    here: win.shown === modelData
                    onClicked: win.show_(modelData)
                }
            }
            Repeater {
                model: win.gettingIds
                ListRow {
                    required property string modelData
                    readonly property var one: win.getting_(modelData)
                    Layout.fillWidth: true
                    text: one.title ?? ""
                    note: one.error ? "stopped" : one.paused ? "paused" : one.total > 0 && one.done < one.total ? Math.floor(100 * one.done / one.total) + " %" : one.engine?.step === "building" ? one.engine.done + " %" : ""
                    dot: one.error ? Look.warn : Look.accent
                    here: win.shown === "getting:" + modelData
                    onClicked: win.show_("getting:" + modelData)
                }
            }
            ListRow { Layout.fillWidth: true; Layout.topMargin: 4; mark: "plus"; text: "Add a model"; here: win.shown === "add"; onClicked: win.show_("add") }
        }
    }
    ColumnLayout {
        id: foot
        x: 12
        width: parent.width - 24
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 14
        spacing: 12
        Memory {
            readonly property var card: kite.state.card ?? {}
            Layout.fillWidth: true
            Layout.leftMargin: 12
            Layout.rightMargin: 12
            title: "Card"
            total: card.total ?? 0
            free: card.free ?? 0
            ours: card.ours ?? 0
            others: card.others ?? []
        }
        Memory {
            readonly property var normal: kite.state.memory ?? {}
            Layout.fillWidth: true
            Layout.leftMargin: 12
            Layout.rightMargin: 12
            title: "Memory"
            total: normal.total ?? 0
            free: normal.free ?? 0
            ours: normal.ours ?? 0
        }
        ListRow { Layout.fillWidth: true; mark: "gear"; text: "Settings"; here: win.shown === "settings"; onClicked: win.show_("settings") }
    }
}
