import QtQuick
import QtQuick.Controls
import QtQuick.Shapes
import "../../../shared" as Shared

CheckBox {
    id: root

    required property var theme
    property string settingDescription: ""
    property string settingKey: ""
    property bool trailingIndicator: false

    implicitHeight: 42
    spacing: 11
    focusPolicy: Qt.StrongFocus

    indicator: Item {
        id: toggleIndicator
        implicitWidth: 34
        implicitHeight: 18
        x: 0
        y: (root.height - height) / 2





        Item {
            objectName: root.theme.active ? ("prismToggleDohnaArtwork") : ""
            visible: true
            x: -3
            y: -3
            width: toggleIndicator.width + 6
            height: toggleIndicator.height + 6
            // Supersample just the small artwork, preserving its display size
            // and leaving room for the outer stroke and antialiased fringe.
            layer.enabled: true
            layer.smooth: true
            layer.textureSize: Qt.size(Math.ceil(width * 4), Math.ceil(height * 4))

            Shape {
                id: dohnaToggleCut
                objectName: root.theme.active ? ("prismToggleDohnaCut") : ""
                x: 3
                y: 3
                width: toggleIndicator.width
                height: toggleIndicator.height
                antialiasing: true
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeColor: root.activeFocus || root.checked ? root.theme.selectionEdge : root.theme.ink
                    strokeWidth: root.activeFocus ? 3 : 2
                    fillColor: root.checked ? root.theme.accent : root.theme.paper
                    startX: 2
                    startY: 2
                    PathLine {
                        objectName: root.theme.active ? ("prismToggleDohnaPathTopRight") : ""
                        x: dohnaToggleCut.width - 5
                        y: 0
                    }
                    PathLine {
                        objectName: root.theme.active ? ("prismToggleDohnaPathBottomRight") : ""
                        x: dohnaToggleCut.width
                        y: dohnaToggleCut.height - 3
                    }
                    PathLine {
                        objectName: root.theme.active ? ("prismToggleDohnaPathBottomLeft") : ""
                        x: 4
                        y: dohnaToggleCut.height
                    }
                    PathLine { x: 2; y: 2 }
                }
            }

            Rectangle {
                objectName: root.theme.active ? ("prismToggleDohnaKnob") : ""
                antialiasing: true
                width: 9
                height: 9
                x: 3 + (root.checked ? toggleIndicator.width - width - 5 : 5)
                y: 3 + (toggleIndicator.height - height) / 2
                rotation: root.checked ? -7 : 5
                color: root.checked ? root.theme.violet : root.theme.ink
                border.color: root.theme.ink
                border.width: 1
                Behavior on x { NumberAnimation { duration: root.theme.popPressMotion } }
            }
        }
    }

    contentItem: Text {
        leftPadding: root.indicator.width + root.spacing
        text: root.text
        color: root.enabled ? root.theme.text : root.theme.textDim
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 15
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
