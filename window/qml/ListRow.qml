import QtQuick
import QtQuick.Templates as T

// A model in the list.
T.AbstractButton {
    id: row
    property string mark: ""
    property color dot: "transparent"
    property string note: ""
    property bool here: false
    property bool bare: false    // without a dot or a mark
    implicitHeight: 40
    focusPolicy: Qt.StrongFocus
    Keys.onReturnPressed: click()
    Accessible.name: text
    contentItem: Item {
        Rectangle { visible: row.mark === "" && !row.bare; x: 12; anchors.verticalCenter: parent.verticalCenter; width: 8; height: 8; radius: 4; color: row.dot }
        Mark { visible: row.mark !== ""; x: 8; anchors.verticalCenter: parent.verticalCenter; shape: row.mark; color: name.color }
        Words {
            id: name
            x: row.bare ? 12 : 32
            width: parent.width - x - 14 - (note.visible ? note.width + 8 : 0)
            anchors.verticalCenter: parent.verticalCenter
            text: row.text
            elide: Text.ElideRight
            weight: row.here ? 580 : 460
            color: row.here || row.hovered ? Look.ink : Look.soft
        }
        Words { id: note; visible: text !== ""; anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: row.note; font.pixelSize: 12; color: Look.faint; figures: true }
    }
    background: Rectangle {
        radius: Look.tight
        color: row.here ? Look.here : row.hovered ? Look.under : "transparent"
        Ring { inset: 0; visible: row.visualFocus }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
