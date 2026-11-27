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
    property bool underline: false
    property bool tableCell: false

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
        color: root.tableCell ? "transparent"
               : root.underline ? root.theme.controlSurface : root.theme.inputSurface
        border.color: root.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
        border.width: root.activeFocus ? 2 : root.underline || root.tableCell ? 0 : 1

        Rectangle {
            visible: root.underline && !root.activeFocus
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: root.theme.lineStrong
        }
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
