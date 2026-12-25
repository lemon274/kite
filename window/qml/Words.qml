import QtQuick

// Ordinary text. Everything is shown as plain text, since much of it comes
// from file names and web pages.
Text {
    property int weight: 400
    property int optical: 14     // the size its shapes are drawn for
    property bool figures: false // digits of equal width, for numbers that change
    color: Look.ink
    textFormat: Text.PlainText
    renderType: Look.letters
    font.family: Look.face
    font.pixelSize: 14
    font.variableAxes: ({ "wght": weight, "opsz": optical })
    font.features: figures ? { "tnum": 1 } : {}
}
