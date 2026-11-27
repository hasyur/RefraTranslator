import QtQuick
import QtQuick.Controls
import "../../../shared" as Shared

CheckBox {
    id: root

    required property var theme
    property string settingDescription: ""
    property string settingKey: ""
    property bool trailingIndicator: false

    implicitHeight: 42
    spacing: 11
    focusPolicy: Qt.StrongFocus

    indicator: Item {
        id: toggleIndicator
        implicitWidth: 34
        implicitHeight: root.trailingIndicator ? 14 : 18
        x: root.trailingIndicator ? Math.max(0, root.width - width) : 0
        y: (root.height - height) / 2

        Rectangle {
            objectName: root.theme.active ? ("prismToggleTrack") : ""
            anchors.fill: parent
            color: root.checked
                   ? Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.24)
                   : root.trailingIndicator ? root.theme.inputTrack : "transparent"
            opacity: root.trailingIndicator && !root.enabled ? 0.65 : 1
            border.color: root.activeFocus || root.checked
                          ? (root.trailingIndicator ? root.theme.accentText : root.theme.accent)
                          : root.theme.lineStrong
            border.width: root.activeFocus ? 2 : root.trailingIndicator ? 0 : 1
        }

        Rectangle {
            objectName: root.theme.active ? ("prismToggleKnob") : ""
            width: root.trailingIndicator ? 10 : 8
            height: width
            readonly property int inset: root.trailingIndicator ? 4 : 5
            x: root.checked ? parent.width - width - inset : inset
            y: (parent.height - height) / 2
            color: root.trailingIndicator
                   ? (!root.enabled ? root.theme.textDim
                      : root.checked ? root.theme.accentText : root.theme.textSoft)
                   : (root.checked ? root.theme.accent : root.theme.textDim)
            Behavior on x { NumberAnimation { duration: root.theme.fast } }
        }


    }

    contentItem: Text {
        leftPadding: root.trailingIndicator ? 0 : root.indicator.width + root.spacing
        rightPadding: root.trailingIndicator ? root.indicator.width + root.spacing : 0
        text: root.text
        color: root.enabled ? root.theme.text : root.theme.textDim
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 15
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
