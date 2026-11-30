import QtQuick
import QtQuick.Controls
import "../../../shared" as Shared

Switch {
    id: root

    required property var theme
    property string settingDescription: ""
    property string settingKey: ""

    spacing: 12
    leftPadding: 0
    rightPadding: 0
    implicitHeight: 38
    hoverEnabled: true

    indicator: Rectangle {
        x: root.width - width
        y: (root.height - height) / 2
        implicitWidth: 39
        implicitHeight: 23
        radius: height / 2
        color: root.checked ? "#211b27" : "#c6bfc3"
        border.width: root.activeFocus ? 2 : 0
        border.color: root.theme.accentText
        opacity: root.enabled ? 1 : 0.65

        Rectangle {
            width: 15
            height: 15
            radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            x: root.checked ? parent.width - width - 4 : 4
            color: root.checked ? "#70eadb" : "#fffdf7"
        }
    }

    contentItem: Text {
        rightPadding: root.indicator.width + root.spacing
        text: root.text
        color: root.enabled ? "#211b27" : root.theme.textDim
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 16
        font.weight: Font.DemiBold
        verticalAlignment: Text.AlignVCenter
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
