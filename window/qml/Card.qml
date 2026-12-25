import QtQuick
import QtQuick.Layouts

// A panel with some things that belong together.
Rectangle {
    id: card
    property string title: ""
    property alias spacing: body.spacing
    default property alias content: body.data
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight + 38
    radius: Look.round
    color: Look.card
    ColumnLayout {
        id: column
        x: 20
        y: 18
        width: parent.width - 40
        height: parent.height - 38
        spacing: 12
        Words { Layout.fillWidth: true; visible: text !== ""; wrapMode: Text.Wrap; text: card.title; font.pixelSize: 13; color: Look.soft }
        ColumnLayout { id: body; Layout.fillWidth: true; Layout.fillHeight: true; spacing: 8 }
    }
}
