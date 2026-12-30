import QtQuick
import QtQuick.Templates as T

// Something to paste into another app. The whole row copies it.
T.AbstractButton {
    id: row
    property string label: ""
    property string value: ""
    property bool secret: false
    property bool done: false
    implicitHeight: words.implicitHeight + 14
    focusPolicy: Qt.StrongFocus
    onClicked: { kite.copy(value); done = true; later.restart(); }
    Keys.onReturnPressed: click()
    Accessible.name: "Copy " + label.toLowerCase()
    Timer { id: later; interval: 1500; onTriggered: row.done = false }
    contentItem: Item {
        Column {
            id: words
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 70
            spacing: 3
            Words { text: row.label; font.pixelSize: 12; color: Look.faint }
            Text {
                width: parent.width
                text: row.secret ? "•".repeat(12) : row.value
                textFormat: Text.PlainText
                renderType: Look.letters
                font.family: Look.mono
                font.pixelSize: 14
                font.features: { "calt": 0, "liga": 0 }     // -- and // stay two signs, as they are typed
                color: Look.ink
                wrapMode: Text.WrapAnywhere
            }
        }
        Row {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            Words { visible: row.done; text: "Copied"; font.pixelSize: 12; color: Look.soft; anchors.verticalCenter: parent.verticalCenter }
            Mark { shape: row.done ? "check" : "copy"; color: row.done ? Look.good : row.hovered ? Look.ink : Look.faint }
        }
    }
    background: Rectangle {
        anchors.fill: parent
        anchors.leftMargin: -10
        anchors.rightMargin: -10
        radius: Look.tight
        color: row.hovered ? Look.raised : "transparent"
        Ring { inset: 0; visible: row.visualFocus }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
