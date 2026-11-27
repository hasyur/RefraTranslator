import QtQuick
import QtQuick.Shapes
import QtQuick.Controls
import "../../../shared" as Shared

TextField {
    id: root

    required property var theme
    property string accessibleName: ""
    property string settingDescription: ""
    property string settingKey: ""

    Accessible.name: root.accessibleName.length > 0 ? root.accessibleName : root.placeholderText

    implicitHeight: 42
    leftPadding: 12
    rightPadding: 12
    color: root.theme.text
    placeholderTextColor: root.theme.textDim
    selectionColor: root.theme.accent
    selectedTextColor: root.theme.ink
    font.family: root.theme.uiFontFor(text.length > 0 ? text : placeholderText)
    font.pixelSize: 15

    background: Rectangle {
        objectName: root.theme.active ? ("prismTextFieldBackground") : ""
        clip: true
        color: root.theme.inputSurface
        border.color: root.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
        border.width: root.activeFocus ? 2 : 1




    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
