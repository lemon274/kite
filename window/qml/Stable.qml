import QtQuick

// A list of names that only changes when the names do. The service sends its
// whole state each time, and rows made from that directly would be made anew.
QtObject {
    property var from: []
    property var list: []
    onFromChanged: if (JSON.stringify(from) !== JSON.stringify(list)) list = from
}
