import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes

Item {
    id: root

    required property var theme
    required property string firstText
    required property string secondText
    required property int currentIndex
    property string firstObjectName: ""
    property string secondObjectName: ""
    property string firstDescription: ""
    property string secondDescription: ""
    property string firstSettingKey: ""
    property string secondSettingKey: ""
    property bool outlined: false
    signal activated(int index)

    implicitHeight: 42
    Layout.fillWidth: true
    opacity: enabled ? 1 : 0.55

    Rectangle {
        anchors.fill: parent
        color: root.theme.dohna ? root.theme.inputSurface : root.theme.controlSurface
        border.color: root.theme.lineStrong
        border.width: root.outlined ? 1 : 0
    }

    Shape {
        id: highlight
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        readonly property real middle: width / 2
        readonly property real cut: 14

        ShapePath {
            strokeWidth: 0
            fillColor: root.theme.buttonPrimary
            startX: root.currentIndex === 0 ? 0 : highlight.middle + highlight.cut / 2
            startY: 0
            PathLine { x: root.currentIndex === 0 ? highlight.middle + highlight.cut / 2 : highlight.width; y: 0 }
            PathLine { x: root.currentIndex === 0 ? highlight.middle - highlight.cut / 2 : highlight.width; y: highlight.height }
            PathLine { x: root.currentIndex === 0 ? 0 : highlight.middle - highlight.cut / 2; y: highlight.height }
            PathLine { x: root.currentIndex === 0 ? 0 : highlight.middle + highlight.cut / 2; y: 0 }
        }
        ShapePath {
            strokeWidth: 0
            fillColor: root.theme.accent
            startX: highlight.middle + highlight.cut / 2 - (root.currentIndex === 0 ? 4 : 0)
            startY: 0
            PathLine { x: highlight.middle + highlight.cut / 2 + (root.currentIndex === 0 ? 0 : 4); y: 0 }
            PathLine { x: highlight.middle - highlight.cut / 2 + (root.currentIndex === 0 ? 0 : 4); y: highlight.height }
            PathLine { x: highlight.middle - highlight.cut / 2 - (root.currentIndex === 0 ? 4 : 0); y: highlight.height }
            PathLine { x: highlight.middle + highlight.cut / 2 - (root.currentIndex === 0 ? 4 : 0); y: 0 }
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Repeater {
            model: 2

            Button {
                id: segment
                required property int index
                objectName: !root.theme.active ? "" : index === 0 ? root.firstObjectName : root.secondObjectName
                text: index === 0 ? root.firstText : root.secondText
                focusPolicy: Qt.StrongFocus
                hoverEnabled: true
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.fillHeight: true
                onClicked: root.activated(index)

                contentItem: Text {
                    text: segment.text
                    color: segment.index === root.currentIndex ? root.theme.buttonPrimaryText : root.theme.textSoft
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 14
                    font.weight: segment.index === root.currentIndex ? Font.Bold : Font.Medium
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }

                background: Rectangle {
                    color: segment.hovered && segment.enabled ? Qt.rgba(1, 1, 1, 0.05) : "transparent"
                    border.width: segment.visualFocus ? 1 : 0
                    border.color: root.theme.accent
                }

                SettingHint {
                    theme: root.theme
                    target: segment
                    description: segment.index === 0 ? root.firstDescription : root.secondDescription
                    settingKey: segment.index === 0 ? root.firstSettingKey : root.secondSettingKey
                }
            }
        }
    }
}
