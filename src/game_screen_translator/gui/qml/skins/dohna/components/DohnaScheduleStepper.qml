pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../../../shared" as Shared

RowLayout {
    id: root

    required property var theme
    required property int value
    required property int minimum
    required property int maximum
    required property string suffix
    required property string accessibleName
    required property string settingDescription
    required property string settingKey
    required property bool compact
    property int stepSize: 1
    signal edited(int value)

    spacing: root.compact ? 10 : 15

    function submit(candidate) {
        const boundedValue = Math.max(minimum, Math.min(maximum, candidate))
        if (boundedValue !== value)
            edited(boundedValue)
    }

    component StepButton: Button {
        id: stepButton
        property bool increases: false
        implicitWidth: root.compact ? 32 : 36
        implicitHeight: implicitWidth
        padding: 0
        hoverEnabled: true

        background: Rectangle {
            radius: width / 2
            color: stepButton.down ? "#ff2589" : stepButton.increases ? "#211b27" : "transparent"
            border.color: stepButton.activeFocus || stepButton.hovered ? root.theme.accentText : "#9e949d"
            border.width: stepButton.activeFocus ? 2 : 1
            opacity: stepButton.enabled ? 1 : 0.35
        }

        contentItem: Text {
            text: stepButton.text
            color: stepButton.increases ? "#fffdf7" : "#211b27"
            opacity: stepButton.enabled ? 1 : 0.45
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 20
            font.bold: true
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    StepButton {
        objectName: root.theme.active ? "numberStepperDecrease" : ""
        text: "−"
        Accessible.name: "减少" + root.accessibleName
        enabled: root.value > root.minimum
        onClicked: root.submit(root.value - root.stepSize)
    }

    TextField {
        id: editor
        objectName: root.theme.active ? "numberStepperEditor" : ""
        Accessible.name: root.accessibleName
        Layout.preferredWidth: Math.max(root.compact ? 60 : 86,
                                        Math.ceil(valueMetrics.advanceWidth("00000")))
        implicitHeight: root.compact ? 40 : 48
        padding: 0
        text: String(root.value)
        color: "#211b27"
        selectionColor: root.theme.accent
        selectedTextColor: root.theme.ink
        font.family: root.theme.innerDisplayFont
        font.weight: root.theme.innerDisplayWeight
        font.pixelSize: root.compact ? 31 : 40
        horizontalAlignment: Text.AlignRight
        verticalAlignment: Text.AlignVCenter
        validator: IntValidator { bottom: root.minimum; top: root.maximum }
        onEditingFinished: {
            if (acceptableInput)
                root.submit(Number(text))
            text = Qt.binding(() => String(root.value))
        }
        onActiveFocusChanged: {
            if (!activeFocus) {
                Qt.callLater(function() {
                    if (!editor.activeFocus)
                        editor.text = Qt.binding(() => String(root.value))
                })
            }
        }

        background: Rectangle {
            color: "transparent"
            border.color: editor.activeFocus ? root.theme.accentText : "transparent"
        }
    }

    FontMetrics { id: valueMetrics; font: editor.font }

    Text {
        objectName: root.theme.active ? "numberStepperSuffix" : ""
        text: root.suffix
        color: "#655e69"
        font.family: root.theme.monoFontFor(text)
        font.pixelSize: 14
        Layout.preferredWidth: 30
    }

    StepButton {
        objectName: root.theme.active ? "numberStepperIncrease" : ""
        text: "+"
        Accessible.name: "增加" + root.accessibleName
        increases: true
        enabled: root.value < root.maximum
        onClicked: root.submit(root.value + root.stepSize)
    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }
}
