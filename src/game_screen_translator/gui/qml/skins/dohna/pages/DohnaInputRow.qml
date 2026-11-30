pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property bool compact
    property alias title: label.text
    property real labelWidth: -1
    property string settingDescription: ""
    property string settingKey: ""
    property bool separator: true
    default property alias controls: row.data

    implicitHeight: Math.max(compact ? 58 : 80, row.implicitHeight + 10)
    Layout.fillWidth: true

    RowLayout {
        id: row
        anchors.fill: parent
        spacing: 15

        Text {
            id: label
            visible: text.length > 0
            color: root.theme.innerInk
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: root.compact ? 17 : 21
            font.weight: Font.Bold
            Layout.preferredWidth: root.labelWidth

            Shared.SettingHint {
                theme: root.theme
                target: label
                description: root.settingDescription
                settingKey: root.settingKey
            }
        }
    }

    Rectangle {
        visible: root.separator
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: root.theme.innerRule
    }
}
