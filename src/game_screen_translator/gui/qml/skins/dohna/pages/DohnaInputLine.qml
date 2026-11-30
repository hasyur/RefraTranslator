import QtQuick

Rectangle {
    required property var theme
    property bool focused: false
    implicitHeight: 36
    color: "transparent"

    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: parent.focused ? parent.theme.accentText : parent.theme.innerInk
    }
}
