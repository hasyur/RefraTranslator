pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    readonly property bool compact: height < 580
    readonly property bool workbenchVisible: root.Window.window ? root.Window.window.visible : false
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    property bool regionSelectionRequested: false
    property bool regionSelectionWasHidden: false
    property bool regionSelectionSaved: false
    property alias formScroll: captureFormScroll
    signal visualAction(string action)

    function clearRegionSelectionFeedback() {
        root.regionSelectionRequested = false
        root.regionSelectionWasHidden = false
        root.regionSelectionSaved = false
    }

    onWorkbenchVisibleChanged: {
        if (!root.workbenchVisible && root.regionSelectionRequested) {
            root.regionSelectionWasHidden = true
            return
        }
        if (root.workbenchVisible && root.regionSelectionRequested && root.regionSelectionWasHidden) {
            const shouldPulse = root.regionSelectionSaved
            root.clearRegionSelectionFeedback()
            if (shouldPulse) {
                Qt.callLater(function() {
                    if (root.workbenchVisible)
                        root.visualAction("scan")
                })
            }
        }
    }

    Connections {
        target: root.workbench

        function onNoticeRaised(message) {
            if (!root.regionSelectionRequested)
                return
            if (message === "已取消框选")
                root.clearRegionSelectionFeedback()
            else if (message.indexOf("区域已保存到 ") === 0)
                root.regionSelectionSaved = true
        }

        function onErrorRaised(_title, _message) {
            if (root.regionSelectionRequested)
                root.clearRegionSelectionFeedback()
        }
    }

    function selectRegion() {
        root.regionSelectionRequested = true
        root.regionSelectionWasHidden = false
        root.regionSelectionSaved = false
        root.workbench.selectRegion()
    }

    function useFullScreen() {
        root.workbench.useFullScreen()
        root.visualAction("scan")
    }

    DohnaInputScroll {
        id: captureFormScroll
        objectName: root.theme.active ? "captureSettingsScroll" : ""
        anchors.fill: parent
        theme: root.theme
        appShell: root.appShell
        pageKey: "CAPTURE"
        scrollKey: "captureSettings"
        rememberPosition: root.workbench.currentPage === pageKey
        contentHeight: form.implicitHeight

        ColumnLayout {
            id: form
            width: captureFormScroll.width - captureFormScroll.contentInset
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: 42
                Layout.bottomMargin: root.compact ? 10 : 17

                Text {
                    text: "捕获范围"
                    color: root.theme.innerInk
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: root.compact ? 26 : 34
                    font.weight: Font.Black
                    font.letterSpacing: -1.5
                    Layout.fillWidth: true
                }

                DohnaInputCombo {
                    objectName: root.theme.active ? "captureMonitorSelector" : ""
                    theme: root.theme
                    accessibleName: "目标显示器"
                    settingDescription: "选择要捕获游戏画面的显示器。"
                    settingKey: "capture-monitor"
                    model: root.workbench.monitorNames
                    currentIndex: root.workbench.monitorIndex
                    enabled: root.workbench.hasProfile && model.length > 0
                    displayText: currentIndex >= 0 ? "显示器 " + (currentIndex + 1) : currentText
                    Layout.preferredWidth: form.width * 0.3
                    Layout.preferredHeight: 36
                    onActivated: index => root.workbench.setMonitorIndex(index)
                }
            }

            DohnaCaptureDiagram {
                theme: root.theme
                workbench: root.workbench
                Layout.fillWidth: true
                Layout.preferredHeight: Math.max(210, Math.min(root.compact ? 350 : 380, root.height - 235))
            }

            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: root.compact ? 35 : 42

                RowLayout {
                    anchors.fill: parent
                    anchors.bottomMargin: root.compact ? 1 : 5
                    spacing: 10

                    Text {
                        text: "比例示意"
                        color: root.theme.innerMuted
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: "分辨率变化时，选区按比例缩放。"
                        color: root.theme.innerMuted
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                    }
                }

                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: root.theme.innerInk
                }
            }

            RowLayout {
                id: regionHeading
                objectName: root.theme.active ? "captureRegionHeader" : ""
                readonly property string meta: root.workbench.captureDirty ? "• 未保存" : "• 已保存"
                Layout.fillWidth: true
                Layout.topMargin: root.compact ? 12 : 15
                Layout.bottomMargin: root.compact ? 12 : 15
                spacing: root.compact ? 6 : 12

                Text {
                    text: "捕获区域"
                    color: root.theme.innerInk
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: root.compact ? 17 : 21
                    font.weight: Font.Bold
                }
                DohnaInputAction {
                    id: fullDisplay
                    objectName: root.theme.active ? "captureScanAction" : ""
                    theme: root.theme
                    text: "整个显示器"
                    selected: !root.workbench.customRegion
                    enabled: root.workbench.hasProfile
                    onClicked: root.useFullScreen()
                    Shared.SettingHint {
                        theme: root.theme
                        target: fullDisplay
                        description: "将捕获范围设为所选显示器的整个画面。"
                        settingKey: "capture-fullscreen"
                    }
                }
                DohnaInputAction {
                    id: customRegion
                    objectName: root.theme.active ? "captureRegionModeAction" : ""
                    theme: root.theme
                    text: "自定义区域"
                    selected: root.workbench.customRegion
                    enabled: root.workbench.hasProfile
                    onClicked: {
                        if (!root.workbench.customRegion)
                            root.selectRegion()
                    }
                    Shared.SettingHint {
                        theme: root.theme
                        target: customRegion
                        description: "框选或编辑像素值来设置区域，按显示器比例保存并随分辨率换算。"
                        settingKey: "capture-custom"
                    }
                }
                Item { Layout.fillWidth: true }
                Text {
                    visible: root.workbench.captureDirty
                    text: regionHeading.meta
                    color: root.theme.accentText
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 12
                }
                DohnaInputAction {
                    objectName: root.theme.active ? "captureCustomAction" : ""
                    theme: root.theme
                    link: true
                    text: "重新框选区域 ↗"
                    enabled: root.workbench.hasProfile
                    onClicked: root.selectRegion()
                }
            }

            RowLayout {
                objectName: root.theme.active ? "captureRegionFields" : ""
                Layout.fillWidth: true
                Layout.bottomMargin: 2
                spacing: 12
                uniformCellSizes: true

                component Coordinate: DohnaInputStepper {
                    theme: root.theme
                    suffix: "px"
                    stepSize: 10
                    enabled: root.workbench.hasProfile && root.workbench.customRegion
                    Layout.fillWidth: true
                }

                Coordinate {
                    label: "左边界 X"
                    accessibleName: "捕获区域左边界"
                    settingKey: "capture-left"
                    settingDescription: "设置自定义捕获区域的左侧位置。"
                    value: root.workbench.captureLeft
                    maximum: Math.max(0, root.workbench.captureDisplayWidth - root.workbench.captureWidth)
                    onEdited: next => root.workbench.setCaptureRegion(
                        next, root.workbench.captureTop, root.workbench.captureWidth, root.workbench.captureHeight
                    )
                }
                Coordinate {
                    label: "上边界 Y"
                    accessibleName: "捕获区域上边界"
                    settingKey: "capture-top"
                    settingDescription: "设置自定义捕获区域的上侧位置。"
                    value: root.workbench.captureTop
                    maximum: Math.max(0, root.workbench.captureDisplayHeight - root.workbench.captureHeight)
                    onEdited: next => root.workbench.setCaptureRegion(
                        root.workbench.captureLeft, next, root.workbench.captureWidth, root.workbench.captureHeight
                    )
                }
                Coordinate {
                    label: "宽度 W"
                    accessibleName: "捕获区域宽度"
                    settingKey: "capture-width"
                    settingDescription: "设置自定义捕获区域的宽度。"
                    value: root.workbench.captureWidth
                    minimum: 1
                    maximum: Math.max(1, root.workbench.captureDisplayWidth - root.workbench.captureLeft)
                    onEdited: next => root.workbench.setCaptureRegion(
                        root.workbench.captureLeft, root.workbench.captureTop, next, root.workbench.captureHeight
                    )
                }
                Coordinate {
                    label: "高度 H"
                    accessibleName: "捕获区域高度"
                    settingKey: "capture-height"
                    settingDescription: "设置自定义捕获区域的高度。"
                    value: root.workbench.captureHeight
                    minimum: 1
                    maximum: Math.max(1, root.workbench.captureDisplayHeight - root.workbench.captureTop)
                    onEdited: next => root.workbench.setCaptureRegion(
                        root.workbench.captureLeft, root.workbench.captureTop, root.workbench.captureWidth, next
                    )
                }
            }
        }
    }
}
