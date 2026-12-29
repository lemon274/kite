import QtQuick
import QtQuick.Layouts

Card {
    id: card
    property string name: ""
    property var choices: null // the setting whose choices can stand behind an @
    title: "Connect an app"
    spacing: 2
    readonly property var network: kite.state.network ?? ({})
    CopyRow { Layout.fillWidth: true; label: card.network.on ? "Address on this PC" : "Address"; value: kite.state.address ?? "" }
    CopyRow { Layout.fillWidth: true; visible: !!card.network.address; label: "Address for other devices"; value: card.network.address ?? "" }
    CopyRow { Layout.fillWidth: true; label: "Model name"; value: card.name }
    Words {
        Layout.fillWidth: true
        Layout.topMargin: 8
        wrapMode: Text.Wrap
        font.pixelSize: 13
        lineHeight: 1.15
        color: Look.faint
        text: "It works like OpenAI's API. No key is needed; if an app insists, type anything."
            + (card.choices ? " An app can also choose the " + card.choices.title.toLowerCase() + ", with a name like " + card.name + "@" + card.choices.choices[card.choices.choices.length - 1].label.toLowerCase() + "." : "")
    }
    Link { Layout.topMargin: 6; visible: !card.network.on; text: "Use it from another device"; onClicked: win.show_("settings") }
}
