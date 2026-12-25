import QtQuick
import QtQuick.Layouts

// One setting of a model, as an add-on declared it.
ColumnLayout {
    id: row
    property var setting: ({})
    property string modelId
    readonly property bool narrow: width < 560
    readonly property var choices: setting.choices ?? []
    readonly property int at: choices.findIndex(one => one.label === setting.value)
    readonly property string note: choices[at]?.note ?? ""
    spacing: 10

    GridLayout {
        Layout.fillWidth: true
        columns: row.narrow ? 1 : 2
        columnSpacing: 24
        rowSpacing: 10
        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            spacing: 4
            Words { Layout.fillWidth: true; text: row.setting.title ?? ""; weight: 560; wrapMode: Text.Wrap }
            Words {
                Layout.fillWidth: true
                visible: text !== ""
                text: [row.note ? row.note[0].toUpperCase() + row.note.slice(1) + "." : "", row.setting.help ?? ""].filter(part => part).join(" ")
                wrapMode: Text.Wrap
                font.pixelSize: 13
                lineHeight: 1.15
                color: Look.faint
            }
        }
        Choice {
            Layout.alignment: Qt.AlignTop
            Layout.fillWidth: row.narrow
            room: row.narrow ? row.width : row.width * 0.62
            fill: row.narrow
            options: row.choices.map(one => ({ "label": one.label, "note": one.note, "value": one.label }))
            value: row.setting.value
            onPicked: value => win.ask({ "do": "set", "model": row.modelId, "key": row.setting.key, "value": value })
        }
    }
    // What each choice brings, with the chosen one lit.
    Item {
        id: table
        readonly property var lines: row.setting.table ?? []
        readonly property real first: Math.min(170, width * 0.3)
        readonly property real cell: (width - first) / Math.max(1, row.choices.length)
        visible: lines.length > 0 && !row.narrow
        Layout.fillWidth: true
        Layout.topMargin: 4
        implicitHeight: (lines.length + 1) * 28 + 6
        Rectangle { x: table.first + row.at * table.cell; width: table.cell; height: parent.height; radius: Look.tight; color: Look.raised; visible: row.at >= 0; Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutQuad } } }
        Repeater {
            model: visible ? [[""].concat(row.choices.map(one => one.label))].concat(table.lines) : []
            Row {
                id: line
                required property var modelData
                required property int index
                y: 3 + index * 28
                height: 28
                Repeater {
                    model: line.modelData
                    Words {
                        required property var modelData
                        required property int index
                        width: index ? table.cell : table.first
                        height: 28
                        verticalAlignment: Text.AlignVCenter
                        horizontalAlignment: index ? Text.AlignHCenter : Text.AlignLeft
                        text: modelData
                        elide: Text.ElideRight
                        figures: true
                        font.pixelSize: 13
                        weight: index - 1 === row.at ? 580 : 420
                        color: index - 1 === row.at ? Look.ink : line.index === 0 || index === 0 ? Look.soft : Look.faint
                    }
                }
            }
        }
    }
    Words {
        visible: table.lines.length > 0 && row.narrow && row.at >= 0
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        font.pixelSize: 13
        color: Look.soft
        text: table.lines.map(line => line[0] + " " + line[row.at + 1]).join(", ")
    }
}
