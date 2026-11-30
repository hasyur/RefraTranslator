pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Shapes

Button {
    id: root

    required property var theme
    property bool selected: false
    property bool link: false

    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    implicitHeight: 39
    horizontalPadding: link ? 3 : 15
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus

    contentItem: Text {
        text: root.text
        color: !root.enabled ? root.theme.textDim
             : root.selected || root.down ? root.theme.innerPaper
             : root.link ? "#92214e" : root.theme.innerInk
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 15
        font.weight: root.selected ? Font.Bold : Font.Medium
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    background: Shape {
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            objectName: root.theme.active ? "dohnaInputActionFace" : ""
            strokeWidth: root.visualFocus ? 1 : -1
            strokeColor: root.theme.accent
            fillColor: root.down || root.selected ? root.theme.innerInk
                     : root.hovered && root.enabled ? Qt.alpha(root.theme.accent, 0.12) : "transparent"
            startX: 7
            startY: 0
            PathLine { x: root.width; y: 0 }
            PathLine { x: root.width - 7; y: root.height }
            PathLine { x: 0; y: root.height }
            PathLine { x: 7; y: 0 }
        }
    }
}
