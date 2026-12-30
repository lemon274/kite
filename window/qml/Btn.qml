import QtQuick
import QtQuick.Templates as T

T.Button {
    id: control
    property string kind: "plain" // plain, strong, quiet or danger
    property string mark: ""
    property string hint: ""
    implicitWidth: implicitContentWidth + leftPadding + rightPadding
    implicitHeight: 38
    leftPadding: text === "" ? 11 : kind === "quiet" ? 11 : 17
    rightPadding: leftPadding
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1 : 0.45
    Accessible.name: text || hint
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    contentItem: Item {
        // Of the whole text, so a button that has to be narrower knows how wide it would like to be.
        implicitWidth: (control.mark !== "" ? 16 : 0) + (control.text !== "" ? caption.implicitWidth : 0) + (control.mark !== "" && control.text !== "" ? 8 : 0)
        implicitHeight: row.implicitHeight
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 8
            Mark { visible: control.mark !== ""; shape: control.mark; color: caption.color; anchors.verticalCenter: parent.verticalCenter }
            Words {
                id: caption
                visible: text !== ""
                width: Math.min(implicitWidth, control.availableWidth - (control.mark !== "" ? 24 : 0))
                elide: Text.ElideMiddle
                text: control.text
                weight: control.kind === "strong" ? 600 : 520
                color: control.kind === "strong" ? Look.ground : control.kind === "danger" ? Look.bad : control.kind === "quiet" && !control.hovered ? Look.soft : Look.ink
            }
        }
    }
    background: Rectangle {
        radius: Look.tight
        color: control.kind === "strong" ? (control.down ? Look.inkDown : control.hovered ? Look.inkOver : Look.ink)
             : control.down ? Look.edge : control.hovered ? Look.hover : control.kind === "quiet" ? "transparent" : Look.raised
        Ring { visible: control.visualFocus }
    }
    HoverHandler { cursorShape: control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
    Tip { text: control.hint; visible: control.hint !== "" && control.hovered }
}
