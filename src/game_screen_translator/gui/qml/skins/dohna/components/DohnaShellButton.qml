import QtQuick
import QtQuick.Controls
import QtQuick.Shapes

Button {
    id: root

    required property var theme
    property bool navigation: false
    property bool selected: false
    property bool primary: false
    property bool showPlayMark: false
    readonly property bool filled: !navigation || selected
    readonly property color face: !enabled ? theme.innerRule
        : primary ? (down ? "#d01868" : hovered ? "#ff509e" : theme.innerPink)
        : filled ? (down ? "#473747" : theme.innerInk)
        : down || hovered ? "#eee7e4" : "transparent"

    hoverEnabled: true
    padding: 0
    opacity: enabled ? 1 : 0.7
    Accessible.name: text
    Accessible.selected: navigation && selected

    background: Shape {
        id: cut
        objectName: "dohnaShellButtonFace"
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            objectName: "dohnaShellButtonPath"
            strokeWidth: root.activeFocus ? 1.5 : -1
            strokeColor: root.primary ? root.theme.innerInk : root.theme.innerPink
            fillColor: root.face
            startX: 8
            startY: 0
            PathLine { x: cut.width; y: 0 }
            PathLine { x: cut.width - 8; y: cut.height }
            PathLine { x: 0; y: cut.height }
            PathLine { x: 8; y: 0 }
        }

        ShapePath {
            objectName: "dohnaShellSelectionUnderline"
            strokeWidth: -1
            fillColor: root.navigation && root.selected ? root.theme.innerPink : "transparent"
            startX: 0.6
            startY: cut.height - 3
            PathLine { x: cut.width - 7.4; y: cut.height - 3 }
            PathLine { x: cut.width - 8; y: cut.height }
            PathLine { x: 0; y: cut.height }
            PathLine { x: 0.6; y: cut.height - 3 }
        }
    }

    contentItem: Item {
        Row {
            anchors.centerIn: parent
            spacing: 13

            Text {
                objectName: "dohnaShellButtonLabel"
                anchors.verticalCenter: parent.verticalCenter
                text: root.text
                textFormat: Text.PlainText
                color: root.enabled && root.filled && !root.primary ? root.theme.innerPaper : root.theme.innerInk
                font.family: root.theme.innerUiFont
                font.pixelSize: root.navigation ? 15 : root.primary && root.height > 42 ? 18 : 15
                font.weight: !root.navigation || root.selected ? Font.Bold : Font.Medium
            }

            Shape {
                id: play
                anchors.verticalCenter: parent.verticalCenter
                visible: root.showPlayMark
                width: root.height > 42 ? 16 : 12
                height: width
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: -1
                    fillColor: root.theme.innerInk
                    startX: 0
                    startY: 0
                    PathLine { x: play.width; y: play.height / 2 }
                    PathLine { x: 0; y: play.height }
                    PathLine { x: 0; y: 0 }
                }
            }
        }
    }
}
