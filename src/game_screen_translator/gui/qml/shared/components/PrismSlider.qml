import QtQuick
import QtQuick.Controls
import "../../../shared" as Shared

Slider {
    id: root

    required property var theme
    property string accessibleName: ""
    property string settingDescription: ""
    property string settingKey: ""

    Accessible.name: accessibleName
    implicitHeight: 34
    hoverEnabled: true
    live: true
    snapMode: Slider.SnapAlways

    background: Item {
        x: root.leftPadding
        y: root.topPadding + root.availableHeight / 2 - implicitHeight / 2
        implicitWidth: 200
        implicitHeight: root.theme.sliderTrackHeight
        width: root.availableWidth
        height: implicitHeight

        Rectangle {
            anchors.fill: parent
            color: root.theme.inputTrack
            border.color: root.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
            border.width: root.activeFocus ? 2 : root.theme.sliderTrackBorder
        }

        Rectangle {
            width: parent.width * root.visualPosition
            height: parent.height
            color: root.theme.accent
        }
    }

    handle: Rectangle {
        x: root.leftPadding
           + root.visualPosition * (root.availableWidth - width)
        y: root.topPadding + root.availableHeight / 2 - height / 2
        implicitWidth: 20
        implicitHeight: 20
        radius: 2
        rotation: root.pressed ? root.theme.sliderPressedAngle : root.theme.sliderRestAngle
        color: root.pressed ? root.theme.sliderPressedColor : root.theme.inkRaised
        border.color: root.theme.sliderHandleBorderColor
        border.width: root.activeFocus || root.hovered ? 3 : root.theme.sliderHandleBorder
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
