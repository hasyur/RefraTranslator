pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import "../../../shared" as Shared

Switch {
    id: root

    required property var theme
    property bool compact: false
    property string settingDescription: ""
    property string settingKey: ""

    horizontalPadding: 3
    implicitHeight: compact ? 57 : 79
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus

    Accessible.name: text

    contentItem: Text {
        text: root.text
        rightPadding: root.indicator.width + 10
        color: root.enabled ? root.theme.innerInk : root.theme.innerMuted
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: root.compact ? 17 : 21
        font.weight: Font.Bold
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: Rectangle {
        x: root.width - width - root.rightPadding
        y: (root.height - height) / 2
        implicitWidth: 38
        implicitHeight: 22
        radius: height / 2
        color: root.checked ? root.theme.innerInk : "#c6bfc3"
        opacity: root.enabled ? 1 : 0.6
        border.width: root.visualFocus || root.hovered || root.down ? 1 : 0
        border.color: root.theme.accentText

        Rectangle {
            x: root.checked ? parent.width - width - 4 : 4
            anchors.verticalCenter: parent.verticalCenter
            width: 14
            height: 14
            radius: 7
            color: root.checked ? root.theme.innerCyan : "white"
        }
    }

    background: Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: root.theme.innerRule
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
