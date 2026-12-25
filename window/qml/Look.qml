pragma Singleton
import QtQuick

// The colours and sizes of the whole window. Greys for everything, the
// desktop's accent for what is chosen or running, amber and red only when
// something needs attention.
QtObject {
    readonly property color ground: "#101114"
    readonly property color side: "#0b0c0e"
    readonly property color card: "#17181c"
    readonly property color raised: "#1f2127"
    readonly property color hover: "#282b33"
    readonly property color line: "#24262c"
    readonly property color edge: "#34373f"
    readonly property color taken: "#2f333d"

    readonly property color ink: "#ecedf0"
    readonly property color soft: "#a3a7b1"
    readonly property color faint: "#858994"

    // A theme made for light windows may have an accent too dark for this one.
    readonly property color accent: {
        let colour = Qt.color(kite.accent || "#6f9bff");
        for (let i = 0; i < 12 && light(colour) < 0.2; ++i)
            colour = Qt.tint(colour, "#22ffffff");
        return colour;
    }
    readonly property color good: "#4cc38a"
    readonly property color warn: "#e8b259"
    readonly property color bad: "#f2777c"

    function light(colour: color): real {
        const part = v => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
        return 0.2126 * part(colour.r) + 0.7152 * part(colour.g) + 0.0722 * part(colour.b);
    }

    // Text larger than the window began with is drawn from its outlines, which
    // stays sharp at any size.
    readonly property int letters: kite.zoom === 1 ? Text.NativeRendering : Text.CurveRendering
    readonly property string face: "Inter"
    readonly property string mono: "monospace"
    readonly property int round: 14 // cards
    readonly property int tight: 9  // controls
}
