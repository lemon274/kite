pragma Singleton
import QtQuick

// Numbers in words.
QtObject {
    function size(bytes: real): string {
        const gb = bytes / 1073741824;
        return gb >= 99.5 ? Math.round(gb) + " GB" : gb >= 0.95 ? gb.toFixed(1) + " GB" : Math.max(1, Math.round(bytes / 1048576)) + " MB";
    }
    function speed(value: real): string {
        return value >= 100 ? Math.round(value).toString() : value.toFixed(1);
    }
    function lasting(seconds: real): string {
        if (seconds < 90)
            return Math.max(1, Math.round(seconds)) + " s";
        if (seconds < 5400)
            return Math.round(seconds / 60) + " min";
        return (seconds / 3600).toFixed(1).replace(".0", "") + " h";
    }
    function many(count: real): string {
        return Math.round(count).toLocaleString(Qt.locale("en_US"), "f", 0);
    }
}
