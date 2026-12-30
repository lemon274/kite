import QtQuick
import QtQuick.Templates as T

T.Switch {
    id: control
    implicitWidth: 42
    implicitHeight: 24
    focusPolicy: Qt.StrongFocus
    indicator: Rectangle {
        width: 42
        height: 24
        radius: 12
        color: control.checked ? Look.accent : control.hovered ? Look.edgeOver : Look.edge
        Rectangle {
            x: control.checked ? parent.width - width - 3 : 3
            anchors.verticalCenter: parent.verticalCenter
            width: 18
            height: 18
            radius: 9
            color: "#ffffff"
            Behavior on x { NumberAnimation { duration: 120; easing.type: Easing.OutQuad } }
        }
        Ring { radius: 15; visible: control.visualFocus }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
