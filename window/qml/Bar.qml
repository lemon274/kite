import QtQuick
import QtQuick.Templates as T

T.ScrollBar {
    id: control
    implicitWidth: 12
    padding: 3
    minimumSize: 0.06
    visible: size < 1
    contentItem: Rectangle { implicitWidth: 6; radius: 3; color: control.pressed ? Look.soft : control.hovered ? Look.faint : Look.edge }
}
