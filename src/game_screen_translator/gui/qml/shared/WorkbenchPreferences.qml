import QtQuick
import QtQuick.Controls
import QtQuick.Shapes

Popup {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    required property color textColor
    required property color mutedColor
    required property color focusColor
    required property color shadeColor
    required property Item initialFocus
    required property var settings
    property url backdropImage: ""
    property bool handingOffRecording: false
    readonly property bool recording: appShell.hotkeyRecording

    objectName: theme.active ? "refraPreferencesDialog" : ""
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    focus: true
    padding: 0
    closePolicy: recording ? Popup.CloseOnPressOutside
                           : Popup.CloseOnEscape | Popup.CloseOnPressOutside

    Overlay.modal: Item {
        Image {
            anchors.fill: parent
            source: root.backdropImage
            smooth: true
            visible: status === Image.Ready
            cache: false
        }
        Rectangle { anchors.fill: parent; color: root.shadeColor }
    }

    onOpened: {
        if (recording)
            settings.focusCapture()
        else
            initialFocus.forceActiveFocus(Qt.OtherFocusReason)
    }

    onClosed: {
        if (!handingOffRecording)
            appShell.setHotkeyRecording(false)
        handingOffRecording = false
    }

    function switchSkin(skin) {
        handingOffRecording = recording
        workbench.setSkin(skin)
        if (workbench.skinPreference === skin)
            close()
        else
            handingOffRecording = false
    }

    function startRecording() {
        appShell.setHotkeyRecording(true)
        settings.focusCapture()
    }

    function restoreHotkey() {
        appShell.setHotkeyRecording(false)
        workbench.setHotkey("Ctrl+Alt+T")
    }

    function recordHotkey(event) {
        if (!recording)
            return
        event.accepted = true
        if (event.isAutoRepeat)
            return
        if (event.key === Qt.Key_Escape) {
            appShell.setHotkeyRecording(false)
            settings.focusRecord()
            return
        }
        const keyName = hotkeyKeyName(event.key)
        if (!keyName)
            return
        const modifiers = []
        if (event.modifiers & Qt.ControlModifier)
            modifiers.push("Ctrl")
        if (event.modifiers & Qt.AltModifier)
            modifiers.push("Alt")
        if (event.modifiers & Qt.ShiftModifier)
            modifiers.push("Shift")
        if (event.modifiers & Qt.MetaModifier)
            modifiers.push("Win")
        if (!modifiers.length)
            return
        appShell.setHotkeyRecording(false)
        workbench.setHotkey(modifiers.join("+") + "+" + keyName)
        settings.focusRecord()
    }

    function hotkeyKeyName(key) {
        if ((key >= Qt.Key_A && key <= Qt.Key_Z) || (key >= Qt.Key_0 && key <= Qt.Key_9))
            return String.fromCharCode(key)
        if (key >= Qt.Key_F1 && key <= Qt.Key_F24)
            return "F" + (key - Qt.Key_F1 + 1)
        switch (key) {
        case Qt.Key_Space: return "Space"
        case Qt.Key_Tab:
        case Qt.Key_Backtab: return "Tab"
        case Qt.Key_Return:
        case Qt.Key_Enter: return "Enter"
        case Qt.Key_Backspace: return "Backspace"
        case Qt.Key_Insert: return "Insert"
        case Qt.Key_Delete: return "Delete"
        case Qt.Key_Home: return "Home"
        case Qt.Key_End: return "End"
        case Qt.Key_PageUp: return "PageUp"
        case Qt.Key_PageDown: return "PageDown"
        case Qt.Key_Left: return "Left"
        case Qt.Key_Right: return "Right"
        case Qt.Key_Up: return "Up"
        case Qt.Key_Down: return "Down"
        default: return ""
        }
    }

    component DismissButton: Button {
        id: dismiss

        required property var preferences

        objectName: preferences.theme.active ? "refraPreferencesDialogCloseButton" : ""
        width: 34
        height: 34
        padding: 0
        hoverEnabled: true
        Accessible.name: "关闭工作台偏好"

        background: Rectangle {
            color: "transparent"
            border.color: dismiss.visualFocus ? dismiss.preferences.focusColor : "transparent"
            border.width: 2
        }

        contentItem: Text {
            text: "×"
            color: dismiss.hovered ? dismiss.preferences.focusColor : dismiss.preferences.mutedColor
            font.family: "Segoe UI"
            font.pixelSize: 26
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        onClicked: preferences.close()
    }

    component FinishButton: Button {
        id: finish

        required property var preferences
        required property color fillColor
        required property color labelColor
        property color shadowColor: "transparent"

        objectName: preferences.theme.active ? "refraPreferencesDialogAcceptButton" : ""
        text: "完成"
        width: 94
        height: 36
        padding: 0
        hoverEnabled: true

        background: Shape {
            anchors.fill: parent
            ShapePath {
                strokeWidth: -1
                fillColor: finish.shadowColor
                startX: 9; startY: 3
                PathLine { x: finish.width + 3; y: 3 }
                PathLine { x: finish.width - 3; y: finish.height + 3 }
                PathLine { x: 3; y: finish.height + 3 }
                PathLine { x: 9; y: 3 }
            }
            ShapePath {
                strokeWidth: finish.visualFocus ? 2 : -1
                strokeColor: finish.labelColor
                fillColor: finish.hovered ? Qt.lighter(finish.fillColor, 1.1) : finish.fillColor
                startX: 6; startY: 0
                PathLine { x: finish.width; y: 0 }
                PathLine { x: finish.width - 6; y: finish.height }
                PathLine { x: 0; y: finish.height }
                PathLine { x: 6; y: 0 }
            }
        }

        contentItem: Text {
            text: finish.text
            color: finish.labelColor
            font.family: finish.preferences.theme.uiFontFor(text)
            font.pixelSize: 15
            font.weight: Font.Bold
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        onClicked: preferences.close()
    }
}
