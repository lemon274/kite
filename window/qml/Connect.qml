import QtQuick
import QtQuick.Layouts

Card {
    id: card
    property string name: ""
    property var choices: null // the setting whose choices can stand behind an @
    property bool here: true   // so it can be tried
    title: "Connect an app"
    spacing: 2
    readonly property var network: kite.state.network ?? ({})
    CopyRow { Layout.fillWidth: true; label: card.network.on ? "Address on this PC" : "Address"; value: kite.state.address ?? "" }
    CopyRow { Layout.fillWidth: true; visible: !!card.network.address; label: "Address for other devices"; value: card.network.address ?? "" }
    CopyRow { Layout.fillWidth: true; visible: !!card.network.address && !!card.network.key; label: "Key for other devices"; value: card.network.key ?? ""; secret: true }
    CopyRow { Layout.fillWidth: true; label: "Model name"; value: card.name }
    CopyRow {
        readonly property var parts: ["curl ", " --json '", "'"]
        Layout.fillWidth: true
        visible: card.here
        label: "Try it in a terminal"
        value: parts[0] + (kite.state.address ?? "") + "/chat/completions" + parts[1] + JSON.stringify({ "model": card.name, "messages": [{ "role": "user", "content": "Say hello" }] }) + parts[2]
    }
    Words {
        Layout.fillWidth: true
        Layout.topMargin: 8
        wrapMode: Text.Wrap
        font.pixelSize: 13
        lineHeight: 1.15
        color: Look.faint
        text: "It works like OpenAI's API. No key is needed" + (card.network.on && card.network.key ? " on this PC" : "") + "; if an app insists, type anything."
            + (card.choices ? " An app can also choose the " + card.choices.title.toLowerCase() + ", with a name like " + card.name + "@" + card.choices.choices[card.choices.choices.length - 1].label.toLowerCase() + "." : "")
    }
    Link { Layout.topMargin: 6; visible: !card.network.on; text: "Use it from another device"; onClicked: win.show_("settings") }
}
