import QtQuick
import QtQuick.Layouts

GridLayout {
    id: root

    required property var theme
    property string title: ""
    property string meta: ""
    property string description: ""
    property string settingKey: ""
    property bool small: false
    readonly property bool legacy: theme.dohna
    columns: legacy ? 1 : 2
    rowSpacing: 2
    columnSpacing: 8
    Layout.fillWidth: true

    Text {
        text: root.title
        color: root.small ? root.theme.textSoft : root.theme.text
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: root.small ? 12 : 15
        font.weight: root.small ? Font.Normal : root.legacy ? Font.Medium : Font.Bold
        wrapMode: root.legacy ? Text.WordWrap : Text.NoWrap
        elide: root.legacy ? Text.ElideNone : Text.ElideRight
        Layout.fillWidth: true
    }
    Text {
        visible: text.length > 0
        text: root.meta
        color: root.legacy ? root.theme.textDim : root.theme.textSoft
        font.family: root.theme.monoFontFor(text)
        font.pixelSize: 12
        font.letterSpacing: root.legacy ? 0.7 : 0
        wrapMode: root.legacy ? Text.WrapAnywhere : Text.NoWrap
        Layout.fillWidth: root.legacy
    }

    SettingHint {
        theme: root.theme
        target: root
        description: root.description
        settingKey: root.settingKey
        settingPart: "label"
    }
}
