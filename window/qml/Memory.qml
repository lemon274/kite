import QtQuick

// The card's memory: Kite's models, everything else, and what is free.
Column {
    id: bar
    readonly property var card: kite.state.card ?? {}
    readonly property real total: card.total ?? 0
    readonly property real rest: Math.max(0, total - (card.free ?? 0) - (card.ours ?? 0))
    visible: total > 0
    spacing: 9
    Item {
        width: parent.width
        height: 8
        Rectangle { anchors.fill: parent; radius: 4; color: Look.raised }
        Row {
            spacing: 2
            Rectangle {
                width: bar.width * (bar.card.ours ?? 0) / Math.max(1, bar.total)
                height: 8
                radius: 4
                color: Look.accent
                visible: width > 1
                Behavior on width { NumberAnimation { duration: 200 } }
            }
            Rectangle { width: bar.width * bar.rest / Math.max(1, bar.total); height: 8; radius: 4; color: "#4a4d57"; visible: width > 1 }
        }
        HoverHandler { id: over }
        Tip {
            visible: over.hovered
            text: ["Kite: " + Say.size(bar.card.ours ?? 0)].concat((bar.card.others ?? []).map(one => one.name + ": " + Say.size(one.used)))
                .concat(bar.rest > 0 ? ["Everything else together: " + Say.size(bar.rest)] : []).join("\n")
        }
    }
    Words { text: Say.size(bar.card.free ?? 0) + " of " + Math.round(bar.total / 1073741824) + " GB free"; font.pixelSize: 13; color: Look.soft; figures: true }
}
