import QtQuick
import QtQuick.Templates as T

T.TextField {
    id: control
    implicitWidth: 220
    implicitHeight: 42
    leftPadding: 14
    rightPadding: 14
    color: Look.ink
    selectionColor: Look.accent
    selectedTextColor: Look.ground
    placeholderTextColor: "transparent"
    verticalAlignment: TextInput.AlignVCenter
    font.family: Look.face
    font.pixelSize: 14
    renderType: Look.letters
    selectByMouse: true
    background: Rectangle {
        radius: Look.tight
        color: Look.side
        border.width: 1
        border.color: control.activeFocus ? Look.accent : control.hovered ? Look.edge : Look.line
    }
    Words {
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        visible: !control.length && !control.preeditText
        text: control.placeholderText
        color: Look.faint
    }
    HoverHandler { cursorShape: Qt.IBeamCursor }
}
