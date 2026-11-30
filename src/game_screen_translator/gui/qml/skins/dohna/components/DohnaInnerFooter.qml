pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root

    required property var theme
    required property var workbench
    required property real inset
    required property bool compact
    required property bool startPreludePending
    signal saveRequested()
    signal liveToggleRequested()

    readonly property string runLabel: workbench.runPhase === "stopped" ? "已停止" : workbench.runState
    readonly property color runColor: workbench.runTone === "error" ? theme.danger
        : workbench.runTone === "warning" ? theme.amber
        : workbench.running ? theme.spectrumText : theme.innerMuted

    Rectangle {
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        height: 2
        color: root.theme.innerInk
    }

    RowLayout {
        anchors.fill: parent
        anchors.topMargin: 2
        anchors.leftMargin: root.compact ? root.inset : Math.round(root.inset * 0.83)
        anchors.rightMargin: root.inset
        spacing: root.compact ? 8 : 11

        Rectangle {
            Layout.preferredWidth: root.compact ? 7 : 9
            Layout.preferredHeight: implicitWidth
            implicitWidth: root.compact ? 7 : 9
            radius: width / 2
            color: root.workbench.running ? root.runColor : "transparent"
            border.width: root.compact ? 1 : 2
            border.color: root.runColor
        }
        Text {
            objectName: root.theme.active && root.visible ? "dohnaRunStatus" : ""
            text: root.runLabel
            color: root.theme.innerInk
            font.family: root.theme.innerUiFont
            font.pixelSize: 15
            font.weight: Font.DemiBold
        }
        Text {
            id: statusMessage
            objectName: root.theme.active && root.visible ? "workbenchStatusMessage" : ""
            Layout.fillWidth: true
            Layout.leftMargin: 12
            text: root.workbench.statusText === root.workbench.runState ? "" : root.workbench.statusText
            textFormat: Text.PlainText
            color: root.workbench.statusTone === "error" ? root.theme.danger
                : root.workbench.statusTone === "warning" ? root.theme.amber : root.theme.innerMuted
            font.family: root.theme.innerUiFont
            font.pixelSize: 13
            elide: Text.ElideRight

            HoverHandler { id: statusHover }
            ToolTip.visible: statusHover.hovered && statusMessage.truncated
            ToolTip.text: statusMessage.text
        }
        Text {
            visible: root.workbench.settingsDirty
            text: "● 未应用"
            color: root.theme.accentText
            font.family: root.theme.innerUiFont
            font.pixelSize: 13
            Layout.rightMargin: 6
        }

        DohnaShellButton {
            objectName: root.theme.active && root.visible ? "saveAllButton" : ""
            theme: root.theme
            Layout.preferredWidth: root.compact ? 126 : 153
            Layout.preferredHeight: root.compact ? 39 : 49
            text: "应用更改"
            enabled: root.workbench.hasProfile
            onClicked: root.saveRequested()
        }

        DohnaShellButton {
            objectName: root.theme.active && root.visible ? "startLiveButton" : ""
            theme: root.theme
            Layout.preferredWidth: root.compact ? 133 : 215
            Layout.preferredHeight: root.compact ? 39 : 49
            primary: true
            showPlayMark: !root.startPreludePending && root.workbench.runPhase === "stopped"
            text: root.startPreludePending ? "正在点亮光路…" : root.workbench.startButtonText
            enabled: root.workbench.runPhase !== "stopping"
                && !root.startPreludePending && (root.workbench.canStart || root.workbench.running)
            onClicked: root.liveToggleRequested()
        }
    }
}
