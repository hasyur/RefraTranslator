import QtQuick
import QtQuick.Controls

Button {
    id: root

    required property var theme
    property color labelColor: theme.accentText
    property color swatch: "transparent"
    property bool showSwatch: false

    implicitHeight: 38
    hoverEnabled: true
    leftPadding: 0
    rightPadding: 0

    background: null

    contentItem: Row {
        spacing: 9

        Rectangle {
            visible: root.showSwatch
            anchors.verticalCenter: parent.verticalCenter
            width: 25
            height: 25
            color: root.swatch
            border.width: root.activeFocus ? 2 : 1
            border.color: root.activeFocus ? root.theme.accentText : "#211b27"
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: root.text
            color: root.enabled ? root.labelColor : root.theme.textDim
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 16
            font.weight: Font.DemiBold
            font.underline: root.activeFocus || root.hovered
        }
    }
}
