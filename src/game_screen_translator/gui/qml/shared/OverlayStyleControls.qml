pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts

GridLayout {
    id: root

    required property var theme
    required property var workbench
    property bool stacked: false
    columns: stacked ? 2 : 4
    columnSpacing: 8
    rowSpacing: 5
    enabled: workbench.hasProfile

    component StyleButton: Button {
        id: button
        property color swatch: "transparent"
        property bool showSwatch: false
        implicitHeight: 32
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        Layout.fillWidth: true

        background: Rectangle {
            color: button.down ? root.theme.inputTrack : root.theme.inputSurface
            border.width: root.theme.dohna || button.activeFocus ? 2 : 1
            border.color: button.activeFocus || button.hovered ? root.theme.accentText
                                                                : root.theme.lineStrong
        }

        contentItem: RowLayout {
            spacing: 6

            Item { Layout.fillWidth: true }

            Rectangle {
                visible: button.showSwatch
                color: button.swatch
                border.color: root.theme.lineStrong
                Layout.preferredWidth: 12
                Layout.preferredHeight: 12
            }

            Text {
                text: button.text
                color: button.enabled ? root.theme.text : root.theme.textDim
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 13
            }

            Item { Layout.fillWidth: true }
        }
    }

    StyleButton {
        objectName: root.theme.active ? "overlaySelectFont" : ""
        text: "选择字体…"
        onClicked: fontDialog.open()
    }

    StyleButton {
        objectName: root.theme.active ? "overlayResetFont" : ""
        text: "恢复默认字体"
        enabled: root.workbench.overlayFontPath.length > 0
        onClicked: root.workbench.resetOverlayFont()
    }

    StyleButton {
        objectName: root.theme.active ? "overlayPickTextColor" : ""
        text: "译文字色"
        swatch: root.workbench.overlayTextColor
        showSwatch: true
        onClicked: {
            textColorDialog.selectedColor = swatch
            textColorDialog.open()
        }
    }

    StyleButton {
        objectName: root.theme.active ? "overlayPickOutlineColor" : ""
        text: "描边颜色"
        swatch: root.workbench.overlayOutlineColor
        showSwatch: true
        onClicked: {
            outlineColorDialog.selectedColor = swatch
            outlineColorDialog.open()
        }
    }

    Text {
        objectName: root.theme.active ? "overlayFontLabel" : ""
        Layout.columnSpan: root.stacked ? 1 : 3
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        text: root.workbench.overlayFontLabel
        color: root.theme.textSoft
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 13
        textFormat: Text.PlainText
        elide: Text.ElideRight
        ToolTip.visible: fontLabelHover.hovered && root.workbench.overlayFontPath.length > 0
        ToolTip.text: text + "\n" + root.workbench.overlayFontPath
        ToolTip.delay: 500
        HoverHandler { id: fontLabelHover }
    }

    CheckBox {
        objectName: root.theme.active ? "overlayOutlineToggle" : ""
        text: "启用描边"
        checked: root.workbench.overlayOutlineEnabled
        onToggled: root.workbench.setOverlayOutlineEnabled(checked)
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 13
        palette.base: root.theme.inputSurface
        palette.light: root.theme.inputTrack
        palette.mid: root.theme.lineStrong
        palette.windowText: root.theme.text
        palette.text: root.theme.accentText
        palette.highlight: root.theme.accentText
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
