import QtQuick
import QtQuick.Layouts

Card {
    id: card
    property string name: ""
    property var choices: null // the setting whose choices can stand behind an @
    property bool here: true   // so it can be tried
    property string makes: ""
    readonly property string base: kite.state.address ?? ""
    readonly property var calls: ({
        "": "curl " + base + "/chat/completions --json '" + JSON.stringify({ "model": name, "messages": [{ "role": "user", "content": "Say hello" }] }) + "'",
        "image": "curl " + base + "/images/generations -H 'Accept: image/png' -o kite.png --json '" + JSON.stringify({ "model": name, "prompt": "A red kite over a green hill" }) + "'",
        "music": "curl " + base + "/music/generations -H 'Accept: audio/*' -o song.mp3 --json '" + JSON.stringify({ "model": name, "prompt": "Calm piano, slow and warm", "lyrics": words ? "[verse]\nThe wind is high" : undefined, "seconds": 30 }) + "'",
        "transcript": "curl " + base + "/audio/transcriptions -F model=" + name + " -F file=@recording.mp3"
    })
    readonly property bool words: (win.models.find(one => one.name === name)?.lyrics ?? "") === "needed"
    readonly property var paths: ({ "image": "/images/generations", "music": "/music/generations", "transcript": "/audio/transcriptions" })
    title: "Connect an app"
    spacing: 2
    readonly property var network: kite.state.network ?? ({})
    CopyRow { Layout.fillWidth: true; label: card.network.on ? "Address on this PC" : "Address"; value: kite.state.address ?? "" }
    CopyRow { Layout.fillWidth: true; visible: !!card.network.address; label: "Address for other devices"; value: card.network.address ?? "" }
    CopyRow { Layout.fillWidth: true; visible: !!card.network.address && !!card.network.key; label: "Key for other devices"; value: card.network.key ?? ""; secret: true }
    CopyRow { Layout.fillWidth: true; label: "Model name"; value: card.name }
    CopyRow {
        Layout.fillWidth: true
        visible: card.here
        label: "Try it in a terminal"
        value: card.calls[card.makes] ?? ""
    }
    Words {
        Layout.fillWidth: true
        Layout.topMargin: 8
        wrapMode: Text.Wrap
        font.pixelSize: 13
        lineHeight: 1.15
        color: Look.faint
        text: (card.makes === "music" ? "OpenAI's API has nothing for music, so this is Kite's own: " + card.paths.music + "." : "It works like OpenAI's API" + (card.makes ? ", at " + card.paths[card.makes] : "") + ".") + " No key is needed" + (card.network.on && card.network.key ? " on this PC" : "") + "; if an app insists, type anything."
            + (card.choices ? " An app can also choose the " + card.choices.title.toLowerCase() + ", with a name like " + card.name + "@" + card.choices.choices[card.choices.choices.length - 1].label.toLowerCase() + "." : "")
    }
    Link { Layout.topMargin: 6; visible: !card.network.on; text: "Use it from another device"; onClicked: win.show_("settings") }
}
