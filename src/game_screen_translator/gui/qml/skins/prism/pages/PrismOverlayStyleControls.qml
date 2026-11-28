pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import "../components"
import "../../../shared" as Shared

ColumnLayout {
    id: root

    required property var theme
    required property var workbench
    required property color headingBlue
    signal maskAdjusted()
    spacing: 0

    component StyleLabel: Text {
        color: root.theme.text
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 16
        font.weight: Font.DemiBold
    }

    component ColorRow: ColumnLayout {
        id: row

        required property string title
        required property string buttonName
        required property color currentColor
        property bool subordinate: false
        signal requested()
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 52
            spacing: 8

            StyleLabel {
                text: row.title
                font.pixelSize: row.subordinate ? 15 : 16
                font.weight: row.subordinate ? Font.Normal : Font.DemiBold
                Layout.fillWidth: true
            }

            Button {
                id: picker

                objectName: root.theme.active ? row.buttonName : ""
                readonly property string colorValue: {
                    const color = row.currentColor
                    const hex = [color.r, color.g, color.b]
                        .map(channel => Math.round(channel * 255).toString(16).padStart(2, "0"))
                        .join("").toUpperCase()
                    return "#" + hex + (color.a < 1 ? " · " + Math.round(color.a * 100) + "%" : "")
                }

                Accessible.name: row.title + " " + colorValue
                enabled: root.workbench.hasProfile
                hoverEnabled: true
                focusPolicy: Qt.StrongFocus
                padding: 3
                onClicked: row.requested()

                contentItem: RowLayout {
                    spacing: 9

                    Text {
                        text: picker.colorValue
                        color: picker.enabled ? root.theme.text : root.theme.textDim
                        font.family: root.theme.monoFontFor(text)
                        font.pixelSize: 14
                    }

                    Rectangle {
                        Layout.preferredWidth: 30
                        Layout.preferredHeight: 24
                        color: row.currentColor
                        border.color: root.theme.lineStrong
                    }
                }

                background: Rectangle {
                    color: picker.down || picker.hovered ? root.theme.inputTrack : "transparent"
                    border.width: picker.activeFocus ? 2 : 0
                    border.color: root.headingBlue
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: root.theme.line
        }
    }

    RowLayout {
        Layout.fillWidth: true

        StyleLabel {
            text: "字体"
            Layout.fillWidth: true
        }

        PrismButton {
            objectName: root.theme.active ? "overlayResetFont" : ""
            theme: root.theme
            text: "恢复默认字体"
            quiet: true
            tone: "accent"
            leftPadding: 0
            rightPadding: 0
            Layout.preferredWidth: implicitContentWidth + 4
            Layout.preferredHeight: 30
            enabled: root.workbench.hasProfile && root.workbench.overlayFontPath.length > 0
            onClicked: root.workbench.resetOverlayFont()
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 40
        Layout.topMargin: 7
        Layout.bottomMargin: 13
        color: root.theme.workspaceRaised

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 12
            spacing: 8

            StyleLabel {
                objectName: root.theme.active ? "overlayFontLabel" : ""
                text: root.workbench.overlayFontLabel
                textFormat: Text.PlainText
                elide: Text.ElideRight
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                ToolTip.visible: fontHover.hovered && root.workbench.overlayFontPath.length > 0
                ToolTip.text: text + "\n" + root.workbench.overlayFontPath
                ToolTip.delay: 500
                HoverHandler { id: fontHover }
            }

            PrismButton {
                objectName: root.theme.active ? "overlaySelectFont" : ""
                theme: root.theme
                text: "选择字体…"
                primary: true
                angular: true
                Layout.fillHeight: true
                Layout.preferredWidth: 119
                enabled: root.workbench.hasProfile
                onClicked: fontDialog.open()
            }
        }

        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: root.theme.line
        }
    }

    ColorRow {
        Layout.fillWidth: true
        title: "译文字色"
        buttonName: "overlayPickTextColor"
        currentColor: root.workbench.overlayTextColor
        onRequested: {
            textColorDialog.selectedColor = currentColor
            textColorDialog.open()
        }
    }

    PrismToggle {
        objectName: root.theme.active ? "overlayOutlineToggle" : ""
        Layout.fillWidth: true
        Layout.topMargin: 15
        theme: root.theme
        text: "文字描边"
        trailingIndicator: true
        enabled: root.workbench.hasProfile
        checked: root.workbench.overlayOutlineEnabled
        onToggled: root.workbench.setOverlayOutlineEnabled(checked)
    }

    ColorRow {
        id: outlineColorRow

        objectName: root.theme.active ? "prismOverlayOutlineColorRow" : ""
        Layout.fillWidth: true
        title: "描边颜色"
        buttonName: "overlayPickOutlineColor"
        currentColor: root.workbench.overlayOutlineColor
        subordinate: true
        visible: root.workbench.overlayOutlineEnabled
        onRequested: {
            outlineColorDialog.selectedColor = currentColor
            outlineColorDialog.open()
        }
    }

    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: 24
        spacing: 8

        StyleLabel {
            id: strengthLabel

            Layout.fillWidth: true
            text: "黑色遮罩强度"

            Shared.SettingHint {
                theme: root.theme
                target: strengthLabel
                settingPart: "label"
                settingKey: strength.settingKey
                description: strength.settingDescription
            }
        }

        Text {
            objectName: root.theme.active ? "overlayOpacityValue" : ""
            text: Math.round(root.workbench.overlayOpacity * 100) + "%"
            color: root.headingBlue
            font.family: root.theme.displayFontFor(text)
            font.pixelSize: 34
            font.bold: true
            font.italic: true
        }
    }

    PrismSlider {
        id: strength

        objectName: root.theme.active ? "overlayProjectionAction" : ""
        property bool changedDuringGesture: false
        theme: root.theme
        accessibleName: "黑色遮罩强度"
        settingDescription: "0% 仅模糊。提高强度会加深字幕背景。"
        settingKey: "overlay-opacity"
        from: 0
        to: 1
        stepSize: 0.01
        value: root.workbench.overlayOpacity
        Layout.fillWidth: true

        onMoved: {
            root.workbench.setOverlayOpacity(value)
            if (pressed)
                changedDuringGesture = true
            else
                root.maskAdjusted()
        }
        onPressedChanged: {
            if (!pressed && changedDuringGesture) {
                changedDuringGesture = false
                root.maskAdjusted()
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 0

        Repeater {
            model: [0, 50, 100]

            Text {
                required property int modelData
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                horizontalAlignment: modelData === 0 ? Text.AlignLeft
                                   : modelData === 100 ? Text.AlignRight : Text.AlignHCenter
                text: modelData + "%"
                color: root.theme.textSoft
                font.family: root.theme.monoFontFor(text)
                font.pixelSize: 12
            }
        }
    }

    Dialogs.FileDialog {
        id: fontDialog

        objectName: root.theme.active ? "overlayFontDialog" : ""
        title: "选择译文字体"
        nameFilters: ["字体文件 (*.ttf *.otf *.TTF *.OTF)"]
        onAccepted: root.workbench.setOverlayFontFile(selectedFile)
    }

    Dialogs.ColorDialog {
        id: textColorDialog

        objectName: root.theme.active ? "overlayTextColorDialog" : ""
        title: "选择译文字色"
        options: Dialogs.ColorDialog.ShowAlphaChannel
        onAccepted: root.workbench.setOverlayTextColor(selectedColor)
    }

    Dialogs.ColorDialog {
        id: outlineColorDialog

        objectName: root.theme.active ? "overlayOutlineColorDialog" : ""
        title: "选择描边颜色"
        options: Dialogs.ColorDialog.ShowAlphaChannel
        onAccepted: root.workbench.setOverlayOutlineColor(selectedColor)
    }
}
