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
    readonly property bool grouped: compact || flat
    readonly property int controlHeight: flat ? 35 : 42
    readonly property bool detailed: rowTitle.length > 0
    readonly property bool stackedDetails: detailed && width < 400
    readonly property real compactWidth: compact ? 144 : suffix.length > 0 ? 200 : 176
    readonly property real suffixSpacing: 5
    signal edited(int value)

    columns: detailed && !stackedDetails ? 2 : 1
    columnSpacing: detailed && !stackedDetails ? 12 : 0
    rowSpacing: stackedDetails ? 6 : 0
    implicitWidth: detailed ? 360 : compactWidth
    implicitHeight: detailed
                    ? (stackedDetails
                       ? rowInformation.implicitHeight + controlsRow.implicitHeight + rowSpacing
                       : Math.max(64, rowInformation.implicitHeight, controlsRow.implicitHeight))
                    : controlHeight
    Layout.fillWidth: detailed
    Layout.minimumWidth: detailed ? 260 : compactWidth
    Layout.preferredWidth: detailed ? -1 : compactWidth
    Layout.maximumWidth: detailed || grouped ? Number.POSITIVE_INFINITY : compactWidth

    function submit(candidate) {
        const numeric = Math.max(minimum, Math.min(maximum, Number(candidate)))
        edited(Math.round(numeric))
    }

    ColumnLayout {
        id: rowInformation
        objectName: root.theme.active ? ("numberStepperRowInformation") : ""
        visible: root.detailed
        Layout.fillWidth: true
        Layout.minimumWidth: root.stackedDetails ? 0 : 120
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

    Item {
        implicitWidth: controlsRow.implicitWidth
        implicitHeight: controlsRow.implicitHeight
        Layout.row: root.stackedDetails ? 1 : 0
        Layout.column: root.detailed && !root.stackedDetails ? 1 : 0
        Layout.fillWidth: !root.detailed || root.stackedDetails
        Layout.alignment: root.stackedDetails ? Qt.AlignHCenter : Qt.AlignRight

        Rectangle {
            visible: root.grouped
            anchors.fill: parent
            color: root.flat ? root.theme.workspaceRaised : root.theme.controlSurface
            border.color: editor.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
            border.width: editor.activeFocus ? 2 : root.flat ? 0 : 1
        }

        RowLayout {
            id: controlsRow
            objectName: root.theme.active ? ("numberStepperControlsRow") : ""
            anchors.fill: parent
            spacing: root.detailed ? 8 : 0

            PrismButton {
                id: decreaseButton
                objectName: root.theme.active ? ("numberStepperDecrease") : ""
                theme: root.theme
                text: "−"
                quiet: root.grouped
                Accessible.name: "减少" + root.accessibleName
                implicitWidth: root.detailed ? 30 : root.compact ? 32 : 42
                implicitHeight: root.controlHeight
                Layout.preferredWidth: implicitWidth
                enabled: root.enabled && root.value > root.minimum
                onClicked: root.submit(root.value - root.stepSize)
            }

            TextField {
                id: editor
                objectName: root.theme.active ? ("numberStepperEditor") : ""
                Layout.fillWidth: !root.detailed
                Layout.minimumWidth: root.detailed
                                     ? 148 : root.compact ? 80 : root.suffix.length > 0 ? 116 : 92
                Layout.preferredWidth: root.detailed ? 148 : -1
                Layout.maximumWidth: root.detailed
                                     ? 148 : Number.POSITIVE_INFINITY
                implicitHeight: root.controlHeight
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
                    color: root.grouped ? "transparent" : root.theme.inputSurface
                    border.color: editor.activeFocus ? root.theme.accent : root.theme.lineStrong
                    border.width: root.grouped ? 0 : editor.activeFocus ? 2 : 1
                }

                Text {
                    id: suffixLabel
                    objectName: root.theme.active ? ("numberStepperSuffix") : ""
                    visible: root.suffix.length > 0 && (!root.compact || root.flat)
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
                quiet: root.grouped
                tone: root.flat ? "accent" : "neutral"
                Accessible.name: "增加" + root.accessibleName
                implicitWidth: root.detailed ? 30 : root.compact ? 32 : 42
                implicitHeight: root.controlHeight
                Layout.preferredWidth: implicitWidth
                enabled: root.enabled && root.value < root.maximum
                onClicked: root.submit(root.value + root.stepSize)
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
