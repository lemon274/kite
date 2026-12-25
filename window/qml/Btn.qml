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
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 8
            Mark { visible: control.mark !== ""; shape: control.mark; color: caption.color; anchors.verticalCenter: parent.verticalCenter }
            Words {
                id: caption
                visible: text !== ""
                text: control.text
                weight: control.kind === "strong" ? 600 : 520
                color: control.kind === "strong" ? Look.ground : control.kind === "danger" ? Look.bad : control.kind === "quiet" && !control.hovered ? Look.soft : Look.ink
            }
        }
    }
    background: Rectangle {
        radius: Look.tight
        color: control.kind === "strong" ? (control.down ? "#c9ccd4" : control.hovered ? "#ffffff" : Look.ink)
             : control.down ? Look.edge : control.hovered ? Look.hover : control.kind === "quiet" ? "transparent" : Look.raised
        Ring { visible: control.visualFocus }
    }
    HoverHandler { cursorShape: control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor }
    Tip { text: control.hint; visible: control.hint !== "" && control.hovered }
}
