import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: root

    required property var theme
    required property var workbench
    spacing: 5

    Text {
        text: "样式示例"
        color: root.theme.textSoft
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 13
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 44
        clip: true
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#557398" }
            GradientStop { position: 1; color: "#a5b7cc" }
        }

        Rectangle {
            anchors.fill: parent
            color: Qt.rgba(0, 0, 0, root.workbench.overlayOpacity)
        }

        OverlaySubtitle {
            objectName: root.theme.active ? "overlaySampleSubtitle" : ""
            anchors.fill: parent
            anchors.margins: 5
            workbench: root.workbench
            text: "继续游戏　Continue"
            subtitlePixelSize: 22
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
