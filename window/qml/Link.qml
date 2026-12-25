import QtQuick
import QtQuick.Templates as T

T.AbstractButton {
    id: control
    implicitWidth: implicitContentWidth
    implicitHeight: implicitContentHeight + 4
    focusPolicy: Qt.StrongFocus
    Keys.onReturnPressed: click()
    contentItem: Words {
        text: control.text
        font.pixelSize: 13
        weight: 500
        color: control.hovered ? Look.ink : Look.accent
    }
    background: Item { Ring { visible: control.visualFocus } }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
