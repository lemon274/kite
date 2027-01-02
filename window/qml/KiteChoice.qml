import QtQuick
import QtQuick.Layouts

// A setting of Kite itself with a few choices, which the service names.
GridLayout {
    id: line
    property string key
    property string title
    property string note
    readonly property var choices: kite.state.settings?.[key + "_choices"] ?? []      // pairs, the usual one first
    Layout.fillWidth: true
    columns: width >= 620 ? 2 : 1
    columnSpacing: 24
    rowSpacing: 10
    ColumnLayout {
        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        spacing: 4
        Words { Layout.fillWidth: true; wrapMode: Text.Wrap; text: line.title; weight: 560 }
        Words { Layout.fillWidth: true; visible: text !== ""; text: line.note; wrapMode: Text.Wrap; font.pixelSize: 13; lineHeight: 1.15; color: Look.faint }
    }
    Choice {
        Layout.alignment: Qt.AlignTop
        room: line.columns === 1 ? line.width : line.width * 0.55
        options: line.choices.map(one => ({ "label": one[1], "value": one[0] }))
        value: kite.state.settings?.[line.key]
        onPicked: value => win.ask({ "do": "change", "key": line.key, "value": value })
    }
}
