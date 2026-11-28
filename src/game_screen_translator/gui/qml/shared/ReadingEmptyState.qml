import QtQuick
import QtQuick.Shapes
import QtQuick.Layouts

Item {
    id: root

    required property var theme
    required property string title
    required property string detail
    property bool showArtwork: true

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width, 440)
        spacing: 13

        Shape {
            visible: root.showArtwork
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 96
            Layout.preferredHeight: 54
            Layout.bottomMargin: 17
            preferredRendererType: Shape.CurveRenderer

            ShapePath {
                strokeWidth: 1.5
                strokeColor: root.theme.lineStrong
                fillColor: "transparent"
                startX: 1; startY: 10
                PathLine { x: 1; y: 1 }
                PathLine { x: 13; y: 1 }
                PathMove { x: 83; y: 1 }
                PathLine { x: 95; y: 1 }
                PathLine { x: 95; y: 10 }
                PathMove { x: 1; y: 44 }
                PathLine { x: 1; y: 53 }
                PathLine { x: 13; y: 53 }
                PathMove { x: 83; y: 53 }
                PathLine { x: 95; y: 53 }
                PathLine { x: 95; y: 44 }
            }
            ShapePath {
                strokeWidth: 1.5
                strokeColor: root.theme.textDim
                fillColor: "transparent"
                startX: 22; startY: 17
                PathLine { x: 72; y: 17 }
                PathMove { x: 22; y: 27 }
                PathLine { x: 59; y: 27 }
                PathMove { x: 22; y: 37 }
                PathLine { x: 67; y: 37 }
            }
        }

        Text {
            text: root.title
            color: root.theme.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 25
            font.weight: Font.Bold
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Text {
            text: root.detail
            color: root.theme.textSoft
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 15
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
    }
}
