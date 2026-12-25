import QtQuick

// Around whatever has the keyboard.
Rectangle {
    property int inset: 3
    anchors.fill: parent
    anchors.margins: -inset
    radius: Look.tight + inset
    color: "transparent"
    border.width: 2
    border.color: Look.accent
}
