pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../../../shared" as Shared

ColumnLayout {
    id: root

    required property var theme
    required property string accessibleName
    required property string settingKey
    required property string settingDescription
    required property int value
    required property int maximum
    property string label: ""
    property string suffix: ""
    property int minimum: 0
    property int stepSize: 1
    signal edited(int value)

    spacing: 0

    function submit(candidate) {
        if (candidate !== root.value)
            root.edited(Math.max(root.minimum, Math.min(root.maximum, candidate)))
    }

    Text {
        visible: root.label.length > 0
        text: root.label + " / " + root.suffix
        color: root.theme.innerMuted
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 13
    }

    Item {
        Layout.fillWidth: true
        implicitHeight: 38

        DohnaInputLine {
            objectName: root.theme.active ? "captureCoordinateLine" : ""
            anchors.fill: parent
            theme: root.theme
            focused: coordinateEditor.activeFocus
        }

        RowLayout {
            anchors.fill: parent
            spacing: 2

            TextField {
                id: coordinateEditor
                objectName: root.theme.active ? "numberStepperEditor" : ""
                Accessible.name: root.accessibleName
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumWidth: 0
                padding: 0
                leftPadding: 0
                text: String(root.value)
                inputMethodHints: Qt.ImhDigitsOnly
                validator: IntValidator { bottom: root.minimum; top: root.maximum }
                color: enabled ? root.theme.innerInk : root.theme.textDim
                selectionColor: root.theme.accent
                selectedTextColor: root.theme.innerInk
                font.family: root.theme.monoFont
                font.pixelSize: root.label.length > 0 ? 21 : 17
                font.weight: Font.DemiBold
                background: null

                onEditingFinished: {
                    if (acceptableInput)
                        root.submit(Number(text))
                }
                onActiveFocusChanged: {
                    if (!activeFocus && !acceptableInput)
                        coordinateEditor.text = Qt.binding(function() { return String(root.value) })
                }

                Shared.SettingHint {
                    theme: root.theme
                    target: coordinateEditor
                    description: root.settingDescription
                    settingKey: root.settingKey
                }
            }

            Text {
                objectName: root.theme.active ? "numberStepperSuffix" : ""
                visible: root.label.length === 0 && root.suffix.length > 0
                text: root.suffix
                color: root.theme.innerMuted
                font.family: root.theme.monoFontFor(text)
                font.pixelSize: 12
                Layout.rightMargin: 5
            }

            DohnaInputAction {
                objectName: root.theme.active ? "numberStepperDecrease" : ""
                theme: root.theme
                text: "−"
                Accessible.name: "减少" + root.accessibleName
                Layout.preferredWidth: 28
                Layout.fillHeight: true
                horizontalPadding: 0
                enabled: root.value > root.minimum
                onClicked: root.submit(root.value - root.stepSize)
            }
            DohnaInputAction {
                objectName: root.theme.active ? "numberStepperIncrease" : ""
                theme: root.theme
                text: "+"
                Accessible.name: "增加" + root.accessibleName
                Layout.preferredWidth: 28
                Layout.fillHeight: true
                horizontalPadding: 0
                enabled: root.value < root.maximum
                onClicked: root.submit(root.value + root.stepSize)
            }
        }
    }
}
