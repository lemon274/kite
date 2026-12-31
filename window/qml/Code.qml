import QtQuick

// A name as it is written elsewhere: a file, or how its weights are kept.
Text {
    textFormat: Text.PlainText
    renderType: Look.letters
    font.family: Look.mono
    font.features: { "calt": 0, "liga": 0 }     // -- and // stay two signs, as they are typed
    color: Look.ink
}
