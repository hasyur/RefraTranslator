pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls

Button {
    id: root

    required property var theme
    required property bool selected
    required property bool compact

    padding: 0
    bottomPadding: 6
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.description: selected ? "当前标签" : ""

    contentItem: Text {
        text: root.text
        color: root.selected ? root.theme.innerInk : root.theme.innerMuted
        font.family: root.theme.uiFontFor(text)
        font.weight: root.selected ? Font.Black : Font.DemiBold
        font.pixelSize: root.selected ? (root.compact ? 26 : 34) : (root.compact ? 16 : 21)
        font.letterSpacing: root.selected ? -1.5 : 0
        verticalAlignment: Text.AlignVCenter
    }

    background: Item {
        Rectangle {
            anchors.fill: parent
            color: "transparent"
            border.color: root.theme.accent
            border.width: root.visualFocus ? 1 : 0
        }
        Rectangle {
            visible: root.selected || root.hovered
            anchors.bottom: parent.bottom
            width: parent.width
            height: root.selected ? 4 : 1
            color: root.theme.innerPink
        }
    }
}
