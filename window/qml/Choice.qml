import QtQuick
import QtQuick.Templates as T

// A few choices side by side, one of them taken. Too many for the room go on more lines.
Rectangle {
    id: choice
    property var options: [] // [{ label, note, value, warn }]
    property var value
    property real room: 10000 // all there is for it; it becomes tighter before it becomes wider
    property bool fill: false
    signal picked(var value)

    readonly property int pad: natural(24) <= room ? 24 : natural(14) <= room ? 14 : 6
    readonly property bool lines: natural(6) > room
    function natural(pad: int): real {
        let sum = 6;
        for (let i = 0; i < rows.count; ++i)
            sum += (rows.itemAt(i)?.wide ?? 0) + pad + 2;
        return sum;
    }
    implicitWidth: fill ? 0 : Math.min(room, row.implicitWidth + 6)   // filling, the layout decides; its own width would keep it from shrinking
    implicitHeight: row.implicitHeight + 6
    radius: Look.tight
    color: Look.side
    border.width: 1
    border.color: Look.line
    Stable { id: stable; from: choice.options }
    Flow {
        id: row
        x: 3
        y: 3
        width: choice.lines ? choice.room - 6 : 100000   // never its own width, which follows from this
        spacing: 2
        Repeater {
            id: rows
            model: stable.list
            T.Button {
                id: option
                required property var modelData
                required property int index
                readonly property real wide: words.implicitWidth
                readonly property bool taken: modelData.value === choice.value
                implicitWidth: choice.lines ? Math.min(choice.room - 6, wide + 16) : wide + (choice.fill ? (choice.width - choice.natural(0)) / Math.max(1, rows.count) : choice.pad)
                implicitHeight: 32
                focusPolicy: Qt.StrongFocus
                text: modelData.label
                Accessible.name: text
                Accessible.checked: taken
                onClicked: if (!taken) choice.picked(modelData.value)
                Keys.onLeftPressed: if (index > 0) rows.itemAt(index - 1).forceActiveFocus(Qt.TabFocusReason)
                Keys.onRightPressed: if (index < rows.count - 1) rows.itemAt(index + 1).forceActiveFocus(Qt.TabFocusReason)
                Keys.onReturnPressed: click()
                contentItem: Words {
                    id: words
                    text: option.text
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    weight: option.taken ? 580 : 450
                    color: option.modelData.warn ? Look.warn : option.taken || option.hovered ? Look.ink : Look.soft
                }
                background: Rectangle {
                    radius: 7
                    color: option.taken ? Look.taken : "transparent"
                    Ring { inset: 2; radius: 9; visible: option.visualFocus }
                }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                Tip { text: option.modelData.note ?? ""; visible: text !== "" && option.hovered }
            }
        }
    }
}
