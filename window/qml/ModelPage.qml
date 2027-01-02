import QtQuick
import QtQuick.Layouts

// One model: how it is doing, how to use it, and its settings.
ColumnLayout {
    id: page
    property var model: ({})
    property bool wide: false
    property bool more: false
    readonly property string how: model.state ?? "off"
    readonly property string makes: model.makes ?? ""          // "" for one that writes
    readonly property bool aside: !!model.on_processor         // it has nothing of the card
    readonly property bool there: ["ready", "writing", "measuring"].includes(how)
    readonly property var last: model.last ?? null
    readonly property real live: model.live ?? 0
    readonly property bool told: !!last && (last.long || !model.measured)      // its speed says more than the one measured
    readonly property real full: last?.room > 0 ? last.filled / last.room : 0  // how much of the context the last chat took
    readonly property var visibleKeys: (model.settings ?? []).filter(one => !one.more).map(one => one.key)
    readonly property var moreKeys: (model.settings ?? []).filter(one => one.more).map(one => one.key)
    readonly property var coming: model.engine?.getting ?? null // its engine, on its way
    readonly property bool meanwhile: !!coming && !!model.engine?.ready // it was chosen instead of the one it runs on until then
    readonly property bool several: (model.engine?.here ?? 1) > 1
    // Other models that make way when this one is loaded, and when it was last used.
    readonly property string makeWay: (model.leaves ?? []).length ? " " + Say.both(model.leaves) + (model.leaves.length > 1 ? " leave" : " leaves") + " the card for it then." : ""
    readonly property string used: model.used ? " Last used " + Say.moment(model.used) + "." : ""
    readonly property bool seesPictures: !!model.pictures && setting("pictures").value !== "Off"
    function setting(key: string): var { return (model.settings ?? []).find(one => one.key === key) ?? {}; }
    // Of a model that lives beside the card: what there is of normal memory once others have left, and what is missing.
    readonly property var normal: kite.state.memory ?? null
    readonly property real roomBeside: (normal?.free ?? 0) + ((model.leaves ?? []).length ? normal?.ours ?? 0 : 0)
    readonly property real lacks: model.spread && normal ? model.need.total - model.need.least - roomBeside : 0
    spacing: 20

    GridLayout {
        Layout.fillWidth: true
        columns: page.width >= 560 ? 2 : 1
        columnSpacing: 24
        rowSpacing: 16
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6
            Title { Layout.fillWidth: true; text: page.model.title ?? "" }
            Words {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                color: Look.soft
                text: [page.model.scale, page.model.maker ? "by " + page.model.maker : "", page.model.text, page.model.size, page.model.mixture ? "a mixture of experts" : "", page.seesPictures ? "can look at pictures" : "", page.model.edits > 0 ? "changes pictures too" : "", (page.model.languages ?? []).length ? page.model.languages.length + " languages" : ""].filter(part => part).join(", ")
            }
            Words { visible: text !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 13; lineHeight: 1.15; color: Look.warn; text: page.model.warning ?? "" }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 9
                Rectangle {
                    Layout.alignment: Qt.AlignTop
                    Layout.topMargin: 5
                    implicitWidth: 8
                    implicitHeight: 8
                    radius: 4
                    color: page.there ? Look.good : page.how === "off" ? Look.edge : Look.accent
                    // In steps: the processor draws this window, and while it fades that is the whole
                    // window for each picture on the screen. On a fast one that took nearly two cores,
                    // which a model that partly runs on the processor needs itself.
                    SequentialAnimation on opacity {
                        running: page.how === "loading" || page.how === "writing"
                        loops: Animation.Infinite
                        PropertyAction { value: 0.35 }
                        PauseAnimation { duration: 600 }
                        PropertyAction { value: 1 }
                        PauseAnimation { duration: 600 }
                        onStopped: parent.opacity = 1
                    }
                }
                Words {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    figures: true
                    text: {
                        const m = page.model, quiet = kite.state.settings?.quiet ?? "15";
                        switch (page.how) {
                        case "loading": return "Loading, " + m.loading_for + " s." + (m.loads_in ? " Last time it took " + Math.round(m.loads_in) + " s." : "");
                        case "writing": return page.makes ? (page.makes === "image" ? "Making a picture" : page.makes === "music" ? "Making music" : "Writing down what is said") : (page.live > 0 ? "Writing, " + page.live + " tokens/s" : "Reading what the app sent") + (m.busy > 1 ? ". " + m.busy + " requests at once" : "");
                        case "measuring": return "Reading and writing a made-up text to measure its speed" + (page.several ? " on " + m.running.engine : "");
                        case "leaving": return page.makes ? "Leaving after what it is making" : "Leaving the card after the reply under way";
                        case "ready": return "Ready." + page.used + (quiet === "0" ? (page.aside ? " Stays in memory until you unload it." : " Stays on the card until you unload it or another model needs the room.") : m.quiet_in >= 0 && m.quiet_in < Number(quiet) * 60 - 60 ? (page.aside ? " Leaves memory in " : " Leaves the card in ") + Say.lasting(m.quiet_in) + " if no app needs it." : (page.aside ? " Leaves memory after " : " Leaves the card after ") + kite.state.settings.quiet_choices[quiet] + " without a request.");
                        }
                        if (page.coming && !page.meanwhile)
                            return page.coming.error ? page.coming.error : page.coming.engine?.step === "waiting" ? "Its engine waits for the internet." : "Getting its engine ready" + (page.coming.left ? ", about " + Say.lasting(Math.max(60, page.coming.left)) + " left." : ".");
                        if (!m.engine?.title)
                            return "It can't run now.";
                        if (!m.engine.ready)
                            return m.engine?.made ? "Needs its engine first: " + m.engine.title + ", made on this PC in about 7 minutes." : "Needs " + m.engine.title + " first" + (m.engine.size ? ", " + m.engine.size : page.makes ? "" : ", 640 MB") + ".";
                        return (m.note || (page.aside ? "Not in memory." : "Not on the card.") + " It loads by itself when an app asks for it.") + page.makeWay + page.used;
                    }
                }
            }
        }
        Row {
            Layout.alignment: Qt.AlignTop
            spacing: 8
            Btn { visible: page.how === "ready" && !page.makes; text: "Measure speed"; hint: "Reads and writes a made-up text for a few seconds"; onClicked: win.ask({ "do": "measure", "model": page.model.id }) }
            Btn { visible: page.several && !page.makes && (page.how === "ready" || page.how === "off"); text: "Compare engines"; hint: "Loads it on each of its engines and measures them there five times, in one or two minutes"; onClicked: win.ask({ "do": "compare", "model": page.model.id }) }
            Btn { visible: page.there; text: "Unload"; hint: page.aside ? "Frees the memory it has. Shift+Esc unloads all of them." : "Takes this model off the card. Shift+Esc takes all of them off."; onClicked: win.ask({ "do": "unload", "model": page.model.id }) }
            Btn { visible: page.how === "loading"; text: "Stop"; onClicked: win.ask({ "do": "unload", "model": page.model.id }) }
            Btn { visible: page.how === "off" && !!page.model.engine?.ready; kind: "strong"; text: "Load"; hint: "Ctrl+Enter." + page.makeWay; onClicked: win.load(page.model.id) }
            Btn { visible: page.how === "off" && !!page.model.engine?.title && !page.model.engine.ready && (!page.coming || page.coming.error !== "") || page.meanwhile && page.coming.error !== ""; kind: page.meanwhile ? "" : "strong"; text: page.coming ? "Try again" : "Get it"; onClicked: win.ask({ "do": "engine", "model": page.model.id }) }
            Btn { visible: !!page.coming && !page.coming.total; text: "Cancel"; onClicked: win.ask({ "do": "cancel", "getting": page.coming.id }) }
        }
    }

    Rectangle {
        readonly property var step: page.coming?.engine ?? null
        visible: !!step && !page.coming.error
        Layout.fillWidth: true
        implicitHeight: 6
        radius: 3
        color: Look.raised
        Rectangle { width: parent.width * (parent.step?.done ?? 0) / Math.max(1, parent.step?.total ?? 1); height: 6; radius: 3; color: Look.accent; visible: width > 2 }
    }
    Words {
        visible: page.meanwhile
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: page.coming?.error ? Look.warn : Look.soft
        text: !page.coming ? "" : page.coming.error ? page.model.engine.chosen + " didn't come: " + page.coming.error
            : "Getting " + page.model.engine.chosen + (page.coming.engine?.step === "waiting" ? ", which waits for the internet" : page.coming.left ? ", about " + Say.lasting(Math.max(60, page.coming.left)) + " left" : "") + ". Until then it runs on " + page.model.engine.title + "."
    }
    Repeater {
        model: (kite.state.troubles ?? []).filter(one => one.model === "" || one.model === "card" || one.model === page.model.id)
        Trouble { required property var modelData; trouble: modelData }
    }
    Words {
        visible: !!page.model.failed
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Look.warn
        text: page.model.failed ? "A request failed " + Say.moment(page.model.failed.when) + ". " + page.model.failed.text : ""
    }
    Words {
        visible: (page.model.spill ?? 0) > 0
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Look.warn
        text: Say.size(page.model.spill ?? 0) + " of it didn't fit on the card and runs from normal memory, so it writes slower."
    }
    Words {
        visible: !!page.model.error
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: Look.warn
        text: page.model.error ?? ""
    }
    Link { visible: !!page.model.error; text: "See the add-ons in Settings"; onClicked: win.show_("settings") }

    MakerPage { visible: !!page.makes; Layout.fillWidth: true; model: page.makes ? page.model : ({}); there: page.there }
    Card {
        visible: !page.makes
        title: ""
        GridLayout {
            Layout.fillWidth: true
            columns: 2
            uniformCellWidths: true
            columnSpacing: 24
            component Figure: ColumnLayout {
                id: number
                property string title
                property string value
                property string unit
                property string note
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                spacing: 6
                Words { text: number.title; font.pixelSize: 13; color: Look.soft }
                Row {
                    spacing: 6
                    Words { id: figure; text: number.value; font.pixelSize: 28; font.letterSpacing: -0.5; weight: 600; optical: 28; figures: true }
                    Words { anchors.baseline: figure.baseline; text: number.unit; color: Look.soft }
                }
                Words { Layout.fillWidth: true; text: number.note; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.faint }
            }
            Figure {
                title: "Writing speed"
                value: page.how === "writing" && page.live > 0 ? page.live : page.told ? Say.speed(page.last.speed) : page.model.measured ? Say.speed(page.model.measured) : "–"
                unit: value === "–" ? "" : "tokens/s"
                note: page.how === "writing" && page.live > 0 ? "Right now" : page.told ? (page.last.long ? "In a reply of " : "In a short reply of ") + Say.many(page.last.wrote) + " tokens" + (page.model.measured ? ". Measured with these settings: " + Say.speed(page.model.measured) : "") : page.model.measured ? "Measured with these settings" : "Shown once it writes something"
            }
            Figure {
                title: "Wait before it writes"
                readonly property var wait: page.last?.wait > 0 ? Say.wait(page.last.wait) : ["–", ""]
                value: wait[0]
                unit: wait[1]
                note: page.last ? "It read " + Say.many(page.last.read) + " new tokens first" : "The time it takes to read what the app sent"
            }
        }
        Words {
            visible: page.full > 0
            Layout.fillWidth: true
            Layout.topMargin: 4
            wrapMode: Text.Wrap
            font.pixelSize: 13
            color: page.full >= 0.9 ? Look.warn : Look.faint
            text: page.full >= 1 ? "The last chat filled the whole context, so its reply was cut short. Choose a longer context, or start a new chat in the app."
                : "The last chat filled " + (page.full < 0.01 ? "less than 1" : Math.min(99, Math.round(page.full * 100))) + " % of the context, " + Say.many(page.last?.filled ?? 0) + " tokens."
        }
    }

    Connect { visible: !page.wide && !page.makes; here: !page.model.error; name: page.model.name ?? ""; choices: (page.model.settings ?? []).find(one => one.names) ?? null }

    Card {
        visible: !page.makes
        title: "Settings"
        spacing: 20
        Stable { id: usual; from: page.visibleKeys }
        Repeater {
            model: usual.list
            SettingRow { required property string modelData; Layout.fillWidth: true; setting: page.setting(modelData); modelId: page.model.id ?? ""; loaded: page.there; spread: !!page.model.spread }
        }
        Rectangle { visible: !page.model.error; Layout.fillWidth: true; implicitHeight: 1; color: Look.line }
        Words {
            visible: !page.model.error
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            font.pixelSize: 13
            lineHeight: 1.15
            color: (page.model.short > 0 || page.lacks > 0) && !page.there ? Look.warn : Look.faint
            text: {
                const m = page.model, need = m.need ?? {}, on = m.running ?? {};
                // An app may have asked for other ones, or there was no room for the new ones.
                const other = page.how === "ready" || page.how === "writing" ? (m.settings ?? []).filter(one => one.reloads && one.key in on && on[one.key] !== one.value && !(one.key === "engine" && page.meanwhile)) : [];
                if (other.length)
                    return "On the card now: " + other.map(one => one.title + " " + on[one.key]).join(", ") + ". What is chosen here counts from the next load.";
                if (m.spread)
                    return page.there ? Say.size(m.on_card ?? 0) + " of it is on the card: the chat, and the experts it uses most. The others wait in normal memory."
                        : "It uses whatever is free on the card, at least " + Say.size(need.least ?? 0) + ". The more there is, the faster it writes. The rest of it, up to " + Say.size(need.total - need.least) + ", goes in normal memory."
                          + (m.on_disk > 0 ? " Another " + Say.size(m.on_disk) + " is a table that stays on the disk." : "")
                          + (m.short > 0 ? " Now " + Say.size(m.short) + " is missing." : "")
                          + (page.lacks > 0 ? " Normal memory has " + Say.size(page.roomBeside) + " for it now, so some of the model would be read from the disk over and over, which is slow." : "");
                const all = "With these settings it needs " + Say.size(need.total ?? 0) + " of the card, " + Say.size(need.chat ?? 0) + " of that for the chat.";
                if (m.short > 0 && !page.there)
                    return all + " That is " + Say.size(m.short) + " more than is free now, so part of it would run from normal memory and write slower.";
                return all + (page.there ? "" : " It fits.");
            }
        }
        Link { text: page.more ? "Hide advanced" : "Advanced"; onClicked: page.more = !page.more }
        Stable { id: rare; from: page.more ? page.moreKeys : [] }
        Sampling { visible: page.more && !!page.model.sampling; Layout.fillWidth: true; picks: page.model.sampling ?? null; modelId: page.model.id ?? "" }
        Repeater {
            model: rare.list
            SettingRow { required property string modelData; Layout.fillWidth: true; setting: page.setting(modelData); modelId: page.model.id ?? ""; loaded: page.there; spread: !!page.model.spread }
        }
        ColumnLayout {
            visible: page.more
            Layout.fillWidth: true
            spacing: 10
            Words {
                Layout.fillWidth: true
                wrapMode: Text.WrapAnywhere
                font.pixelSize: 13
                color: Look.faint
                text: (page.model.file ?? "") + (page.model.engine?.title ? "\nRuns on " : "") + (page.model.engine?.title ?? "") + " " + (page.model.engine?.version ?? "")
            }
            Btn { kind: "danger"; text: "Remove from this PC, frees " + (page.model.text ?? ""); onClicked: win.ask({ "do": "remove", "model": page.model.id }) }
        }
    }
}
