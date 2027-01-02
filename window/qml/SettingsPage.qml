import QtQuick
import QtQuick.Layouts

// The little there is to set about Kite itself.
ColumnLayout {
    id: page
    property bool wide: false
    readonly property var settings: kite.state.settings ?? ({})
    readonly property var network: kite.state.network ?? ({})
    readonly property var disk: kite.state.disk ?? null
    readonly property var updates: kite.state.updates ?? []
    readonly property var gaps: kite.state.privacy?.gaps ?? []
    property bool lookingAtKite: false
    property string kiteProblem: ""
    spacing: 20
    Connections { target: kite; function onStateChanged(): void { if (!kite.ready) page.lookingAtKite = false; } }
    Title { text: "Settings" }

    Card {
        spacing: 20
        component Line: GridLayout {
            id: line
            property string title
            property string note
            default property alias content: right.data
            Layout.fillWidth: true
            columns: page.width >= 560 ? 2 : 1
            columnSpacing: 24
            rowSpacing: 10
            ColumnLayout {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                spacing: 4
                Words { text: line.title; weight: 560 }
                Words { Layout.fillWidth: true; visible: text !== ""; text: line.note; wrapMode: Text.Wrap; font.pixelSize: 13; lineHeight: 1.15; color: Look.faint }
            }
            Row { id: right; Layout.alignment: Qt.AlignTop; spacing: 8 }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6
            Line {
                title: "Other devices"
                note: page.network.on && page.network.key ? "Every device on your network that has the key can use Kite while it is open. What they say, and the key, travel over your network unencrypted."
                    : page.network.on ? "Every device on your network can use Kite while it is open, without a key. What they say travels over your network unencrypted."
                                      : "Let other devices on your network use Kite, such as Home Assistant or a phone. Now only this PC can."
                Toggle { checked: page.network.on ?? false; onToggled: win.ask({ "do": "change", "key": "network", "value": checked }) }
            }
            CopyRow { Layout.fillWidth: true; visible: !!page.network.address; label: "Address for other devices"; value: page.network.address ?? "" }
            Words { Layout.fillWidth: true; visible: !!page.network.on && !page.network.address; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.warn; text: "This PC is on no network right now." }
            Words { Layout.fillWidth: true; visible: !!page.network.firewall; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.warn; text: "This PC's firewall still keeps them out. Run this in a terminal to let them in:" }
            CopyRow { Layout.fillWidth: true; visible: !!page.network.firewall; label: "Command"; value: page.network.firewall ?? "" }
        }
        ColumnLayout {
            visible: page.network.on ?? false
            Layout.fillWidth: true
            spacing: 6
            Line {
                title: "Ask them for a key"
                note: page.network.key ? "Give it to an app on another device as its API key. This PC's own apps need none." : "Then only devices you give the key to can use Kite, not everyone on your network."
                Toggle { Accessible.name: "Ask other devices for a key"; checked: !!page.network.key; onToggled: win.ask({ "do": "change", "key": "key", "value": checked }) }
            }
            RowLayout {
                visible: !!page.network.key
                Layout.fillWidth: true
                spacing: 16
                CopyRow { Layout.fillWidth: true; label: "Key"; value: page.network.key ?? "" }
                Btn { text: "Another key"; hint: "The one there is now stops working"; onClicked: win.ask({ "do": "change", "key": "key", "value": "new" }) }
            }
        }
        Line {
            title: "Leave the card after"
            note: "Without a request for this long. The next one brings the model back."
            Choice {
                room: page.width - 40
                options: Object.keys(page.settings.quiet_choices ?? {}).sort((a, b) => (Number(a) || 1e9) - (Number(b) || 1e9)).map(key => ({ "label": page.settings.quiet_choices[key].replace("minutes", "min"), "value": key }))
                value: page.settings.quiet
                onPicked: value => win.ask({ "do": "change", "key": "quiet", "value": value })
            }
        }
        Line {
            visible: (page.settings.frees ?? []).length > 0
            title: "Make room by itself"
            note: "When an app asks for a model and the card is full, Kite has " + (page.settings.frees ?? []).join(" and ") + " unload its model."
            Toggle { checked: page.settings.free_card ?? false; onToggled: win.ask({ "do": "change", "key": "free_card", "value": checked }) }
        }
        KiteChoice { visible: win.kinds.length > 1; key: "after"; title: "After a picture or music"; note: "The model that made it stays on the card for the next one, or the language model that made room comes back at once. Apps on this PC can change this too." }
        KiteChoice { visible: win.kinds.length > 1; key: "listen"; title: "Speech to text runs"; note: "On the processor it never makes a chat or a picture wait. The card is quicker, and Kite only uses it when it has room." }
        Line {
            title: "Colours"
            note: "Of this window."
            Choice {
                room: page.width - 40
                options: Object.keys(page.settings.looks ?? {}).map(key => ({ "label": page.settings.looks[key], "value": key }))
                value: page.settings.look
                onPicked: value => win.ask({ "do": "change", "key": "look", "value": value })
            }
        }
        Line {
            id: own
            readonly property var news: kite.state.kite_newer ?? null
            title: "Kite " + (kite.state.version ?? "")
            note: page.kiteProblem ? page.kiteProblem
                : news?.step === "getting" ? "Getting " + news.version + ", " + Say.size(news.done) + " of " + Say.size(news.size)
                : news?.step ? "Installing " + news.version + ". That can take a minute, and then Kite opens again by itself."
                : news?.version ? news.version + " is out: " + (news.news.length ? news.news.join(" ") + " " : "") + "Updating closes Kite for a moment and takes the models off the card."
                : news?.fresh ? "Updated just now." : news ? "Up to date." : "Kite only checks when you ask."
            Btn {
                enabled: !page.lookingAtKite && !own.news?.step
                kind: own.news?.version ? "strong" : "plain"
                text: own.news?.step ? "Updating" : page.lookingAtKite ? "Checking" : own.news?.version ? "Update" : "Check for updates"
                onClicked: {
                    page.kiteProblem = "";
                    if (own.news?.version)
                        return kite.ask({ "do": "update_kite" }, (value, error) => { page.kiteProblem = error; });
                    page.lookingAtKite = true;
                    kite.ask({ "do": "newer_kite" }, (value, error) => { page.lookingAtKite = false; page.kiteProblem = error; });
                }
            }
            Btn { visible: !!own.news?.version; text: "What is new"; hint: "Opens GitHub"; onClicked: kite.openOutside(kite.state.kite_newer.link) }
        }
        Repeater {       // by number: a line stays the same one while its version is being fetched
            model: page.updates.length
            Line {
                id: engine
                required property int index
                readonly property var about: page.updates[index] ?? ({})
                readonly property var newer: about.newer ?? null
                property bool looking: false
                property string problem: ""
                Connections { target: kite; function onStateChanged(): void { if (!kite.ready) engine.looking = false; } }
                title: (about.title ?? "") + " " + (about.version ?? "")
                note: problem ? problem
                    : newer?.step ? "Getting " + newer.version + ", " + Say.size(newer.done) + " of " + Say.size(newer.size)
                    : newer?.version ? newer.version + " is out, " + Say.size(newer.size) + "."
                    : newer?.updated ? "Updated. It is used from the next load on." + (about.every ? "" : " If a model has trouble with it, go back.")
                    : newer ? "Up to date." : about.every ? "Runs most models. Updates add support for newer ones." : "Runs the models you chose it for. Updates can make it quicker."
                Btn {
                    enabled: !engine.looking && !engine.newer?.step
                    text: engine.newer?.step ? "Updating" : engine.newer?.version ? "Update" : engine.looking ? "Checking" : "Check for updates"
                    onClicked: {
                        engine.problem = "";
                        engine.looking = true;
                        kite.ask({ "do": engine.newer?.version ? "update" : "newer", "engine": engine.about.key }, (value, error) => { engine.looking = false; engine.problem = error; });
                    }
                }
                Btn { visible: !!engine.about.previous; enabled: !engine.newer?.step; text: "Go back to " + (engine.about.previous ?? ""); onClicked: win.ask({ "do": "previous", "engine": engine.about.key }) }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 10
            Line { title: "Models are kept in"; note: (page.disk ? "They take " + Say.size(page.disk.models) + ". The disk has " + Say.size(page.disk.free) + " free, and Kite leaves " + Say.size(page.disk.spare) + " of that alone. " : "") + "Kite also looks in other folders you add. It never changes anything in those." }
            Repeater {
                model: page.settings.folders ?? []
                RowLayout {
                    id: folder
                    required property string modelData
                    required property int index
                    Layout.fillWidth: true
                    Words { Layout.fillWidth: true; text: folder.modelData; elide: Text.ElideMiddle; color: Look.soft }
                    Btn { visible: folder.index === 0; kind: "quiet"; text: "Open"; onClicked: kite.openOutside(folder.modelData) }
                    Btn { visible: folder.index > 0; kind: "quiet"; text: "Leave out"; onClicked: win.ask({ "do": "change", "key": "folder_remove", "value": folder.modelData }) }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Field { id: path; Layout.fillWidth: true; implicitHeight: 38; placeholderText: "Another folder, such as ~/gguf"; onAccepted: add.clicked() }
                Btn { id: add; text: "Add"; enabled: path.text !== ""; onClicked: win.ask({ "do": "change", "key": "folder_add", "value": path.text }, () => path.text = "") }
            }
            Repeater {
                model: page.settings.unreadable ?? []
                Words { required property var modelData; Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; font.pixelSize: 13; color: Look.warn; text: "Can't be used: " + modelData.file + "\n" + modelData.why }
            }
        }
    }

    Card {        // only when one doesn't work: a list of those that do helps nobody
        id: addons
        readonly property var broken: (kite.state.addons ?? []).filter(one => one.error)
        visible: broken.length > 0
        title: "Add-ons that don't work"
        spacing: 12
        Words {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            lineHeight: 1.15
            color: Look.soft
            text: "Kite goes on without them. Change the file, then press Read again."
        }
        Repeater {
            model: addons.broken
            RowLayout {
                id: addon
                required property var modelData
                Layout.fillWidth: true
                spacing: 10
                Rectangle { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; implicitWidth: 8; implicitHeight: 8; radius: 4; color: Look.warn }
                Words { Layout.preferredWidth: 130; text: addon.modelData.name + (addon.modelData.own ? " (yours)" : ""); elide: Text.ElideRight }
                Words { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.warn; text: addon.modelData.error }
            }
        }
        Row {
            spacing: 8
            Btn { text: "Open the folder"; onClicked: kite.openOutside(kite.state.addon_folder) }
            Btn { text: "Read again"; onClicked: win.ask({ "do": "reload" }) }
        }
    }

    Card {
        title: "Keyboard"
        spacing: 8
        Repeater {
            model: [["Up, Down", "The model before or after this one"], ["Ctrl+Enter", "Load the model in view"], ["Shift+Esc", "Take every model off the card"], ["N", "Add a model"],
                    ["Ctrl+Plus, Ctrl+Minus, Ctrl+0", "Larger, smaller or usual text"], ["Ctrl+Q", "Close Kite. The models leave the card, unless kite serve runs it"]]
            RowLayout {
                id: shortcut
                required property var modelData
                Layout.fillWidth: true
                spacing: 16
                Words { Layout.preferredWidth: Math.min(230, page.width * 0.4); Layout.alignment: Qt.AlignTop; wrapMode: Text.Wrap; text: shortcut.modelData[0]; font.pixelSize: 13 }
                Words { Layout.fillWidth: true; wrapMode: Text.Wrap; text: shortcut.modelData[1]; font.pixelSize: 13; color: Look.faint }
            }
        }
    }

    Card {
        title: "Privacy"
        spacing: 10
        Words {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            lineHeight: 1.2
            color: Look.soft
            text: "Nothing you say to a model is stored or logged. The programs that see it have no internet and can't write to the disk; Linux makes sure of that. Kite goes online only to look for something or get it when you ask, at Hugging Face and GitHub."
        }
        Repeater {
            model: page.gaps
            Words { required property string modelData; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Look.warn; text: modelData }
        }
        Repeater {
            model: page.settings.origins ?? []
            RowLayout {
                id: site
                required property string modelData
                Layout.fillWidth: true
                Words { Layout.fillWidth: true; text: site.modelData + " may use Kite"; elide: Text.ElideMiddle }
                Btn { text: "Stop allowing"; onClicked: win.ask({ "do": "change", "key": "origin_remove", "value": site.modelData }) }
            }
        }
    }
}
