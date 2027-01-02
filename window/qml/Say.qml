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
    // A short time with its unit, as two parts.
    function wait(seconds: real): var {
        return seconds < 0.1 ? [Math.max(1, Math.round(seconds * 1000)).toString(), "ms"] : [speed(seconds), "s"];
    }
    function lasting(seconds: real): string {
        if (seconds < 90)
            return Math.max(1, Math.round(seconds)) + " s";
        if (seconds < 5400)
            return Math.round(seconds / 60) + " min";
        return (seconds / 3600).toFixed(1).replace(".0", "") + " h";
    }
    // Of what is shared out, such as "2.4 of 16 GB free".
    function left(free: real, total: real): string {
        return total >= 1099511627776 ? size(free) + " free" : (free / 1073741824).toFixed(1) + " of " + Math.round(total / 1073741824) + " GB free";
    }
    // A moment, given in seconds since 1970: the time today, or else the day.
    function moment(then: real): string {
        const when = new Date(then * 1000), words = Qt.locale();
        return when.toDateString() === new Date().toDateString() ? "at " + when.toLocaleTimeString(words, Locale.ShortFormat) : "on " + when.toLocaleDateString(words, Locale.ShortFormat);
    }
    function about(count: real): string {
        return count >= 999500 ? (count / 1e6).toFixed(1) + "M" : count >= 1000 ? Math.round(count / 1000) + "K" : count.toString();
    }
    function both(names: var): string {
        return names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
    }
    function language(code: string): string {
        return names[code] ?? code;
    }
    readonly property var names: ({ "ar": "Arabic", "zh": "Chinese", "nl": "Dutch", "en": "English", "fr": "French", "de": "German", "el": "Greek", "it": "Italian", "ja": "Japanese", "ko": "Korean", "pl": "Polish", "pt": "Portuguese",
                                    "es": "Spanish", "vi": "Vietnamese", "id": "Indonesian", "ru": "Russian", "th": "Thai", "tr": "Turkish", "hi": "Hindi", "ms": "Malay", "sv": "Swedish", "da": "Danish", "fi": "Finnish",
                                    "cs": "Czech", "fa": "Persian", "hu": "Hungarian", "mk": "Macedonian", "ro": "Romanian", "uk": "Ukrainian", "bg": "Bulgarian", "hr": "Croatian", "yue": "Cantonese", "fil": "Filipino" })
    function many(count: real): string {
        return Math.round(count).toLocaleString(Qt.locale("en_US"), "f", 0);
    }
}
