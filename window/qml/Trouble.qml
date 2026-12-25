import QtQuick
import QtQuick.Layouts

// Something went wrong, and what can be done about it.
Rectangle {
    id: card
    property var trouble: ({})
    property bool open: false
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight + 36
    radius: Look.round
    color: "#1f1b15"
    border.width: 1
    border.color: "#4a3c22"
    ColumnLayout {
        id: column
        x: 20
        y: 18
        width: parent.width - 40
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            Words { Layout.fillWidth: true; text: card.trouble.title ?? ""; weight: 600; font.pixelSize: 15; wrapMode: Text.Wrap }
            Btn { visible: (card.trouble.actions ?? []).length > 0; Layout.margins: -8; kind: "quiet"; mark: "close"; hint: "Hide this"; onClicked: kite.ask({ "do": "dismiss", "trouble": card.trouble.model }) }
        }
        Words { Layout.fillWidth: true; text: card.trouble.text ?? ""; wrapMode: Text.Wrap; color: Look.soft; lineHeight: 1.15 }
        Flow {
            Layout.fillWidth: true
            Layout.topMargin: 6
            spacing: 8
            visible: (card.trouble.actions ?? []).length > 0
            Repeater {
                model: card.trouble.actions ?? []
                Btn {
                    required property var modelData
                    required property int index
                    width: Math.min(implicitWidth, column.width)
                    kind: index === 0 ? "strong" : "plain"
                    text: modelData.label
                    onClicked: win.act(modelData)
                }
            }
        }
        RowLayout {
            visible: !!card.trouble.always
            Layout.topMargin: 6
            spacing: 10
            Toggle { checked: kite.state.settings?.free_card ?? false; onToggled: kite.ask({ "do": "change", "key": "free_card", "value": checked }) }
            Words { text: "Always do this when an app asks"; color: Look.soft }
        }
        Link { visible: !!card.trouble.detail; text: card.open ? "Hide the last lines" : "Show the last lines"; onClicked: card.open = !card.open }
        Text {
            visible: card.open
            Layout.fillWidth: true
            text: card.trouble.detail ?? ""
            textFormat: Text.PlainText
            renderType: Look.letters
            font.family: Look.mono
            font.pixelSize: 12
            color: Look.soft
            wrapMode: Text.WrapAnywhere
        }
    }
}
