pragma Singleton
import QtQuick

// The colours and sizes of the whole window, dark or light. Greys for
// everything, the desktop's accent for what is chosen or running, amber and red
// only when something needs attention.
QtObject {
    id: look
    // What the user chose, or else what the desktop has. It stays while the service is away.
    property string chosen: kite.state.settings?.look ?? ""
    readonly property Connections heard: Connections { target: kite; function onStateChanged(): void { if (kite.ready) look.chosen = kite.state.settings?.look ?? ""; } }
    readonly property string shade: chosen || kite.shade || (Qt.styleHints.colorScheme === Qt.ColorScheme.Light ? "light" : "dark")
    readonly property bool day: shade === "light"

    readonly property color ground: day ? "#f6f6f8" : "#101114"
    readonly property color side: day ? "#ebecf0" : "#0b0c0e"
    readonly property color card: day ? "#ffffff" : "#17181c"
    readonly property color raised: day ? "#eeeff3" : "#1f2127"
    readonly property color hover: day ? "#e3e5ea" : "#282b33"
    readonly property color line: day ? "#e2e4e9" : "#24262c"
    readonly property color edge: day ? "#c6c9d1" : "#34373f"
    readonly property color taken: day ? "#ffffff" : "#2f333d"
    readonly property color under: day ? "#e3e4e9" : "#1b1c21"   // a row under the pointer
    readonly property color here: day ? "#ffffff" : raised       // the row that is open

    readonly property color ink: day ? "#17181c" : "#ecedf0"
    readonly property color soft: day ? "#4c505a" : "#a3a7b1"
    readonly property color faint: day ? "#626671" : "#858994"
    readonly property color inkOver: day ? "#000000" : "#ffffff" // the strong button under the pointer, and pressed
    readonly property color inkDown: day ? "#3c3f48" : "#c9ccd4"
    readonly property color others: day ? "#9a9eaa" : "#4a4d57"  // what other programs have of the memory
    readonly property color edgeOver: day ? "#b3b7c1" : "#444853"

    // A theme's accent may be too dark for a dark window, or too light for a light one.
    readonly property color accent: {
        let colour = Qt.color(kite.accent || "#6f9bff");
        for (let i = 0; i < 12 && (day ? light(colour) > 0.17 : light(colour) < 0.2); ++i)
            colour = Qt.tint(colour, day ? "#22000000" : "#22ffffff");
        return colour;
    }
    readonly property color good: day ? "#1f8a5b" : "#4cc38a"
    readonly property color warn: day ? "#8a5800" : "#e8b259"
    readonly property color bad: day ? "#bf3138" : "#f2777c"
    readonly property color warnBack: day ? "#fdf6e7" : "#1f1b15"
    readonly property color warnLine: day ? "#e5d2a4" : "#4a3c22"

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
