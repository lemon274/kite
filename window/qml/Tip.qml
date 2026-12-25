import QtQuick
import QtQuick.Templates as T

T.ToolTip {
    id: tip
    y: parent ? parent.height + 6 : 0
    x: parent ? Math.round((parent.width - width) / 2) : 0
    delay: 500
    scale: kite.zoom
    transformOrigin: T.Popup.TopLeft
    margins: 8
    padding: 10
    implicitWidth: Math.min(300, words.implicitWidth + 20)
    implicitHeight: words.implicitHeight + 16
    contentItem: Words { id: words; text: tip.text; wrapMode: Text.Wrap; font.pixelSize: 13; color: Look.ink; width: tip.width - 20 }
    background: Rectangle { radius: 8; color: Look.hover; border.width: 1; border.color: Look.edge }
}
