import QtQuick

// The few small signs of the window.
Image {
    property string shape
    property color color: Look.soft
    readonly property var paths: ({
        "copy": "<rect x='5.5' y='5.5' width='8' height='8' rx='2'/><path d='M10.5 5.5V4a1.5 1.5 0 0 0-1.5-1.5H4A1.5 1.5 0 0 0 2.5 4v5A1.5 1.5 0 0 0 4 10.500h1.500'/>",
        "check": "<path d='M3 8.500 6.500 12 13 4.500'/>",
        "plus": "<path d='M8 3v10M3 8h10'/>",
        "close": "<path d='M4 4l8 8M12 4l-8 8'/>",
        "down": "<path d='M4 6l4 4 4-4'/>",
        "gear": "<circle cx='8' cy='8' r='2.200'/><path d='M8 1.800v2M8 12.200v2M1.800 8h2M12.200 8h2M3.600 3.600 5 5M11 11l1.400 1.400M12.400 3.600 11 5M5 11l-1.400 1.400'/>"
    })
    width: 16
    height: 16
    sourceSize: Qt.size(width, height)
    source: "data:image/svg+xml;utf8," + encodeURIComponent("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' fill='none' stroke='" + color.toString().slice(-6).replace(/^/, "#")
        + "' stroke-width='1.500' stroke-linecap='round' stroke-linejoin='round'>" + (paths[shape] ?? "") + "</svg>")
}
