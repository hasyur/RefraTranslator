import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../../../shared" as Shared

GridLayout {
    id: root

    required property var theme
    property int value: 0
    property int minimum: 0
    property int maximum: 100
    property int stepSize: 1
    property string suffix: ""
    property string accessibleName: ""
    property string settingDescription: ""
    property string settingKey: ""
    property string rowTitle: ""
    property string rowMeta: ""
    property bool compact: false
    property bool flat: false
    readonly property bool detailed: false
    readonly property bool stackedDetails: false
    readonly property real compactWidth: compact ? 144 : suffix.length > 0 ? 200 : 176
    readonly property real suffixSpacing: 5
    signal edited(int value)

    columns: 1
    implicitWidth: compactWidth
    implicitHeight: 42
    Layout.fillWidth: false
    Layout.minimumWidth: compactWidth
    Layout.preferredWidth: compactWidth
    Layout.maximumWidth: compactWidth

    function submit(candidate) {
        const numeric = Math.max(minimum, Math.min(maximum, Number(candidate)))
        edited(Math.round(numeric))
    }

    ColumnLayout {
        objectName: root.theme.active ? ("numberStepperRowInformation") : ""
        visible: false
        Layout.fillWidth: true
        Layout.minimumWidth: 120
        Layout.row: 0
        Layout.column: 0
        spacing: 2
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text {
                objectName: root.theme.active ? ("numberStepperRowTitle") : ""
                text: root.rowTitle
                color: root.theme.text
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 15
                font.weight: Font.DemiBold
                elide: Text.ElideNone
                wrapMode: Text.NoWrap
                Layout.fillWidth: true
                Layout.minimumWidth: 0
            }
            Text {
                objectName: root.theme.active ? ("numberStepperRowMeta") : ""
                visible: root.rowMeta.length > 0
                text: root.rowMeta
                color: root.theme.accentText
                font.family: root.theme.monoFontFor(text)
                font.pixelSize: 10
                font.letterSpacing: 0.6
                elide: Text.ElideNone
                wrapMode: Text.NoWrap
                Layout.minimumWidth: 0
            }
        }
        Text {
            text: root.settingDescription
            color: root.theme.textSoft
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
    }

    RowLayout {
        objectName: root.theme.active ? ("numberStepperControlsRow") : ""
        Layout.row: 0
        Layout.column: 0
        Layout.fillWidth: false
        Layout.alignment: Qt.AlignRight
        spacing: 0

    PrismButton {
        id: decreaseButton
        objectName: root.theme.active ? ("numberStepperDecrease") : ""
        theme: root.theme
        text: "−"
        implicitWidth: root.compact ? 32 : 42
        Layout.preferredWidth: implicitWidth
        enabled: root.enabled && root.value > root.minimum
        dohnaEmbedded: true
        dohnaGroupFrame: true
        dohnaGroupVisible: true
        dohnaGroupEnabled: root.enabled
        dohnaGroupWidth: root.width
        dohnaGroupHeight: root.height
        dohnaGroupHovered: decreaseButton.hovered
                                || increaseButton.hovered
                                || decreaseButton.activeFocus
                                || increaseButton.activeFocus
                                || editor.activeFocus
        dohnaGroupPressed: decreaseButton.down || increaseButton.down
        dohnaGroupDivider1X: decreaseButton.width
        dohnaGroupDivider2X: root.width - increaseButton.width
        onClicked: root.submit(root.value - root.stepSize)
    }

    TextField {
        id: editor
        objectName: root.theme.active ? ("numberStepperEditor") : ""
        Layout.fillWidth: true
        Layout.minimumWidth: root.compact ? 80 : root.suffix.length > 0 ? 116 : 92
        Layout.preferredWidth: -1
        Layout.maximumWidth: Number.POSITIVE_INFINITY
        implicitHeight: 42
        text: String(root.value)
        color: root.theme.text
        clip: true
        leftPadding: root.compact ? 6 : 8
        rightPadding: suffixLabel.visible
                      ? 8 + suffixLabel.implicitWidth + root.suffixSpacing
                      : leftPadding
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        font.family: root.theme.monoFontFor(text)
        font.pixelSize: 15
        validator: IntValidator { bottom: root.minimum; top: root.maximum }
        Accessible.name: root.accessibleName
        onEditingFinished: root.submit(text)
        background: Rectangle {
            color: "transparent" 
            border.color: editor.activeFocus ? root.theme.accent : root.theme.lineStrong
            border.width: 0 }

        Text {
            id: suffixLabel
            objectName: root.theme.active ? ("numberStepperSuffix") : ""
            visible: root.suffix.length > 0 && !root.compact
            x: editor.leftPadding
               + Math.max(0, (editor.width
                              - editor.leftPadding
                              - editor.rightPadding
                              - editor.contentWidth) / 2)
               + editor.contentWidth
               + root.suffixSpacing
            anchors.verticalCenter: parent.verticalCenter
            text: root.suffix
            color: root.theme.textDim
            font.family: root.theme.monoFontFor(text)
            font.pixelSize: 13
        }
    }

    PrismButton {
        id: increaseButton
        objectName: root.theme.active ? ("numberStepperIncrease") : ""
        theme: root.theme
        text: "+"
        implicitWidth: root.compact ? 32 : 42
        Layout.preferredWidth: implicitWidth
        enabled: root.enabled && root.value < root.maximum
        dohnaEmbedded: true
        onClicked: root.submit(root.value + root.stepSize)
    }
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
