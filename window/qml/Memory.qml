import QtQuick

// Memory that is shared out: what Kite's models have, everything else, and what is free.
Column {
    id: bar
    property string title
    property real total: 0
    property real free: 0
    property real ours: 0
    property var others: []     // those of the other programs that are known
    readonly property real rest: Math.max(0, total - free - ours)
    visible: total > 0
    spacing: 7
    Item {
        width: parent.width
        height: left.height
        Words { text: bar.title; font.pixelSize: 13; color: Look.soft }
        Words { id: left; anchors.right: parent.right; text: Say.left(bar.free, bar.total); font.pixelSize: 13; color: Look.soft; figures: true }
    }
    Item {
        width: parent.width
        height: 8
        Rectangle { anchors.fill: parent; radius: 4; color: Look.day ? Look.edge : Look.raised }
        Row {
            spacing: 2
            Rectangle {
                width: bar.width * bar.ours / Math.max(1, bar.total)
                height: 8
                radius: 4
                color: Look.accent
                visible: width > 1
                Behavior on width { NumberAnimation { duration: 200 } }
            }
            Rectangle { width: bar.width * bar.rest / Math.max(1, bar.total); height: 8; radius: 4; color: Look.others; visible: width > 1 }
        }
        HoverHandler { id: over }
        Tip {
            visible: over.hovered && bar.others.length > 0
            text: bar.others.map(one => one.name + ": " + Say.size(one.used)).concat("Everything else together: " + Say.size(Math.max(0, bar.rest - bar.others.reduce((sum, one) => sum + one.used, 0)))).join("\n")
        }
    }
    Flow {
        width: parent.width
        spacing: 8
        component Part: Row {
            id: part
            property color color
            property string text
            spacing: 4
            Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 6; height: 6; radius: 3; color: part.color }
            Words { text: part.text; font.pixelSize: 12; color: Look.faint; figures: true }
        }
        Part { visible: bar.ours > 0; color: Look.accent; text: "Kite " + Say.size(bar.ours) }
        Part { visible: bar.rest > 0; color: Look.others; text: "Others " + Say.size(bar.rest) }
    }
}
