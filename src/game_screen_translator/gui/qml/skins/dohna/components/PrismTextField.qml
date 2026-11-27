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
        clip: false
        color: root.theme.inputSurface
        border.color: root.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
        border.width: 2 
        Rectangle {
            objectName: root.theme.active ? ("prismTextFieldDohnaShadow") : ""
            visible: true
            x: 4
            y: 4
            width: parent.width
            height: parent.height
            color: root.theme.stageShadow
            z: -1
        }

        Shape {
            objectName: root.theme.active ? ("prismTextFieldDohnaCorner") : ""
            visible: root.activeFocus
            anchors.right: parent.right
            anchors.top: parent.top
            width: 36
            height: 16
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: root.theme.ink
                strokeWidth: 1
                fillColor: root.theme.violet
                startX: 2
                startY: 0
                PathLine { x: 33; y: 0 }
                PathLine { x: 36; y: 14 }
                PathLine { x: 8; y: 16 }
                PathLine { x: 2; y: 0 }
            }
        }
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
