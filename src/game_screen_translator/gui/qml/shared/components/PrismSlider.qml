import QtQuick
import QtQuick.Controls
import QtQuick.Shapes
import "../../../shared" as Shared

Slider {
    id: root

    required property var theme
    property string accessibleName: ""
    property string settingDescription: ""
    property string settingKey: ""
    readonly property bool slanted: !theme.dohna && theme.sliderSlanted

    Accessible.name: accessibleName
    implicitHeight: 34
    hoverEnabled: true
    live: true
    snapMode: Slider.SnapAlways

    background: Item {
        x: root.leftPadding
        y: root.topPadding + root.availableHeight / 2 - implicitHeight / 2
        implicitWidth: 200
        implicitHeight: root.slanted ? 3 : root.theme.sliderTrackHeight
        width: root.availableWidth
        height: implicitHeight

        Rectangle {
            anchors.fill: parent
            color: root.theme.inputTrack
            border.color: root.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
            border.width: root.activeFocus ? 2 : root.slanted ? 0 : root.theme.sliderTrackBorder
        }

        Rectangle {
            width: parent.width * root.visualPosition
            height: parent.height
            color: root.slanted ? root.theme.accentText : root.theme.accent
        }
    }

    handle: Rectangle {
        x: root.leftPadding
           + root.visualPosition * (root.availableWidth - width)
        y: root.topPadding + root.availableHeight / 2 - height / 2
        implicitWidth: 20
        implicitHeight: 20

        radius: 2
        rotation: root.slanted ? 0 : root.pressed ? root.theme.sliderPressedAngle : root.theme.sliderRestAngle
        color: root.slanted ? "transparent" : root.pressed ? root.theme.sliderPressedColor : root.theme.inkRaised
        border.color: root.theme.sliderHandleBorderColor
        border.width: root.slanted ? 0 : root.activeFocus || root.hovered ? 3 : root.theme.sliderHandleBorder

        Shape {
            id: slantedHandle
            objectName: root.theme.active ? "prismSliderSlantedHandle" : ""
            readonly property color fill: !root.enabled ? root.theme.textDim
                                           : root.pressed ? root.theme.sliderPressedColor
                                           : root.theme.accentText
            visible: root.slanted
            anchors.centerIn: parent
            width: 18
            height: 16
            preferredRendererType: Shape.CurveRenderer

            ShapePath {
                fillColor: slantedHandle.fill
                strokeColor: root.activeFocus || root.pressed ? root.theme.text : "transparent"
                strokeWidth: 1
                startX: 6; startY: 0
                PathLine { x: 18; y: 0 }
                PathLine { x: 12; y: 16 }
                PathLine { x: 0; y: 16 }
                PathLine { x: 6; y: 0 }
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
