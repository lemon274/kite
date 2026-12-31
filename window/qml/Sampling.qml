import QtQuick
import QtQuick.Layouts

// How a model picks its next word. An empty field has its maker's value, in grey.
ColumnLayout {
    id: box
    property var picks: null
    property string modelId
    readonly property var values: picks?.values ?? []
    readonly property bool changed: values.some(one => one.own !== "")
    function value(key: string): var { return values.find(one => one.key === key) ?? {}; }
    spacing: 12

    Words { text: "Sampling"; weight: 560 }
    Words {
        Layout.fillWidth: true
        Layout.topMargin: -8
        wrapMode: Text.Wrap
        font.pixelSize: 13
        lineHeight: 1.15
        color: Look.faint
        text: (box.picks?.known ? "In grey is what its maker advises" + (box.picks.from ? " at huggingface.co/" + box.picks.from : "") + "."
                                : "Its maker's advice isn't known here, so in grey are llama.cpp's usual values.")
            + " Type your own to change one, or empty it to go back. It counts from the next message. Apps that send their own values keep those."
    }
    Stable { id: names; from: box.values.map(one => one.key) }
    GridLayout {
        Layout.fillWidth: true
        columns: box.width >= 560 ? 3 : box.width >= 340 ? 2 : 1
        columnSpacing: 16
        rowSpacing: 16
        uniformCellWidths: true
        Repeater {
            model: names.list
            ColumnLayout {
                id: cell
                required property string modelData
                readonly property var one: box.value(modelData)
                readonly property string own: one.own ?? ""
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                spacing: 6
                Words { text: cell.one.title ?? ""; font.pixelSize: 13; color: Look.soft }
                Field {
                    id: field
                    Layout.fillWidth: true
                    implicitHeight: 38
                    placeholderText: cell.one.maker ?? ""
                    text: ""
                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                    maximumLength: 12
                    Accessible.name: cell.one.title ?? ""
                    property string sent: ""     // on its way to Kite
                    function back(): void { sent = ""; text = cell.own; }
                    Component.onCompleted: back()
                    Keys.onEscapePressed: { back(); focus = false; }
                    onEditingFinished: {
                        const typed = text.trim();
                        if (typed === cell.own || typed !== "" && typed === sent)
                            return;
                        sent = typed;
                        kite.ask({ "do": "set", "model": box.modelId, "key": cell.modelData, "value": typed }, (value, error) => {
                            if (!error)
                                return;
                            win.say(error);
                            field.back();
                        });
                    }
                    // What was set elsewhere shows as well, but not while someone types here.
                    Connections { target: cell; function onOwnChanged(): void { if (!field.activeFocus || field.text.trim() === field.sent) field.back(); } }
                }
                Words { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; lineHeight: 1.1; color: Look.faint; text: cell.one.help ?? "" }
            }
        }
    }
    Link { visible: box.changed; text: "Go back to all of the maker's values"; onClicked: win.ask({ "do": "set", "model": box.modelId, "key": "sampling", "value": "" }) }
    Link { visible: !!box.picks && !box.picks.known && !box.picks.asked; text: "Look for them on Hugging Face"; onClicked: win.ask({ "do": "makers", "model": box.modelId }) }
}
