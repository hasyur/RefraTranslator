import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import "../components"
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    readonly property bool prism: !theme.dohna
    readonly property bool compactForm: prism && height < 540
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    property bool regionSelectionRequested: false
    property bool regionSelectionWasHidden: false
    property bool regionSelectionSaved: false
    property alias formScroll: captureFormScroll
    readonly property bool workbenchVisible: root.Window.window
                                             ? root.Window.window.visible
                                             : false
    signal visualAction(string action)

    function finishRegionSelectionFeedback() {
        if (root.workbenchVisible)
            root.visualAction("scan")
    }

    function clearRegionSelectionFeedback() {
        root.regionSelectionRequested = false
        root.regionSelectionWasHidden = false
        root.regionSelectionSaved = false
    }

    onWorkbenchVisibleChanged: {
        if (!workbenchVisible && regionSelectionRequested) {
            regionSelectionWasHidden = true
            return
        }
        if (workbenchVisible && regionSelectionRequested && regionSelectionWasHidden) {
            const shouldPulse = regionSelectionSaved
            root.clearRegionSelectionFeedback()
            if (shouldPulse)
                Qt.callLater(root.finishRegionSelectionFeedback)
        }
    }

    Connections {
        target: root.workbench

        function onNoticeRaised(message) {
            if (!root.regionSelectionRequested)
                return
            if (message === "已取消框选") {
                root.clearRegionSelectionFeedback()
            } else if (message.indexOf("区域已保存到 ") === 0) {
                root.regionSelectionSaved = true
            }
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

    function updateRegion(field, value) {
        let left = root.workbench.captureLeft
        let top = root.workbench.captureTop
        let width = root.workbench.captureWidth
        let height = root.workbench.captureHeight
        if (field === "left") left = value
        if (field === "top") top = value
        if (field === "width") width = value
        if (field === "height") height = value
        root.workbench.setCaptureRegion(left, top, width, height)
    }

    RowLayout {
        anchors.fill: parent
        spacing: root.prism ? 0 : 16

        PrismPanel {
            objectName: root.theme.active ? ("capturePrimaryPanel") : ""
            theme: root.theme
            motionRole: "primary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: root.prism ? 328 : 380

            ColumnLayout {
                anchors.fill: parent
                spacing: root.prism ? 0 : 16

                SectionHeader {
                    theme: root.theme
                    title: root.prism ? "捕获范围" : "捕获几何"
                    englishTitle: root.prism ? "RANGE" : ""
                    meta: root.prism ? "比例示意" : "CONFIGURATION"
                    Layout.fillWidth: true
                }

                Shared.CaptureGeometry {
                    theme: root.theme
                    workbench: root.workbench
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                }
            }
        }

        PrismPanel {
            objectName: root.theme.active ? ("captureSecondaryPanel") : ""
            theme: root.theme
            raised: true
            motionRole: "secondary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            // Two 144px steppers, 12px column gap, 20px scroll lane and padding.
            rightPadding: root.prism ? 9 : padding
            Layout.preferredWidth: root.prism ? 384 : 364
            Layout.minimumWidth: root.prism ? 360 : 364
            Layout.fillHeight: true

            Flickable {
                id: captureFormScroll
                onContentYChanged: {
                    if (captureScrollSync.active && !captureScrollSync.restoring
                            && root.workbench.currentPage === "CAPTURE")
                        root.appShell.rememberScrollPosition(
                            "CAPTURE", "captureSettings", contentY
                        )
                }
                Shared.ScrollPositionSync {
                    id: captureScrollSync
                    appShell: root.appShell
                    flickable: captureFormScroll
                    pageKey: "CAPTURE"
                    scrollKey: "captureSettings"
                    active: root.theme.active && root.visible
                            && root.workbench.currentPage === "CAPTURE"
                }
                objectName: root.theme.active ? ("captureSettingsScroll") : ""
                anchors.fill: parent
                // Use the panel's lower inset for extra viewport space at shorter heights.
                anchors.bottomMargin: root.prism ? -16 : 0
                contentWidth: width
                contentHeight: form.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: Shared.PrismScrollBar { id: captureBar; theme: root.theme }

                Shared.FocusScrollGuard { flickable: captureFormScroll }

                ColumnLayout {
                    id: form
                    width: parent.width - captureBar.contentInset
                    spacing: root.compactForm ? 3 : root.prism ? 10 : 12

                    SectionHeader {
                        objectName: root.theme.active ? "captureRegionHeader" : ""
                        theme: root.theme
                        title: root.prism ? "区域设置" : "捕获区域"
                        englishTitle: root.prism ? "REGION" : ""
                        meta: root.prism ? (root.workbench.captureDirty ? "• 未保存" : "• 已保存")
                                         : (root.workbench.settingsDirty ? "UNSAVED" : "SAVED")
                        Layout.fillWidth: true
                    }

                    Shared.ReadingFieldLabel {
                        visible: root.prism
                        theme: root.theme
                        title: "目标显示器"
                        description: "选择要捕获游戏画面的显示器。"
                        settingKey: "capture-monitor"
                        Layout.topMargin: root.compactForm ? 6 : 20
                    }
                    Shared.SettingLabel {
                        visible: !root.prism
                        theme: root.theme
                        title: "目标显示器"
                        meta: "PHYSICAL DISPLAY"
                        description: "选择要捕获游戏画面的显示器。"
                        settingKey: "capture-monitor"
                    }
                    PrismComboBox {
                        objectName: root.theme.active ? "captureMonitorSelector" : ""
                        theme: root.theme
                        accessibleName: "目标显示器"
                        settingDescription: "选择要捕获游戏画面的显示器。"
                        settingKey: "capture-monitor"
                        model: root.workbench.monitorNames
                        currentIndex: root.workbench.monitorIndex
                        enabled: root.workbench.hasProfile && model.length > 0
                        displayText: root.prism && currentIndex >= 0
                                     ? "显示器 " + (currentIndex + 1) + "     "
                                       + root.workbench.captureDisplayWidth + " × " + root.workbench.captureDisplayHeight
                                     : currentText
                        Layout.fillWidth: true
                        Layout.preferredHeight: root.compactForm ? 40 : root.prism ? 46 : implicitHeight
                        onActivated: index => root.workbench.setMonitorIndex(index)
                    }

                    Shared.ReadingFieldLabel {
                        visible: root.prism
                        theme: root.theme
                        title: "捕获模式"
                        Layout.topMargin: root.compactForm ? 7 : 16
                    }
                    Shared.ReadingSegmentedControl {
                        visible: root.prism
                        theme: root.theme
                        firstText: "整个显示器"
                        secondText: "自定义区域"
                        firstObjectName: root.prism ? "captureScanAction" : ""
                        secondObjectName: "captureRegionModeAction"
                        firstDescription: "将捕获范围设为所选显示器的整个画面。"
                        secondDescription: "框选或编辑像素值来设置区域，按显示器比例保存并随分辨率换算。"
                        firstSettingKey: "capture-fullscreen"
                        secondSettingKey: "capture-custom"
                        outlined: true
                        currentIndex: root.workbench.customRegion ? 1 : 0
                        enabled: root.workbench.hasProfile
                        onActivated: index => {
                            if (index === 0)
                                root.useFullScreen()
                            else if (!root.workbench.customRegion)
                                root.selectRegion()
                        }
                    }

                    RowLayout {
                        visible: !root.prism
                        Layout.fillWidth: true
                        spacing: 8
                        PrismButton {
                            objectName: root.theme.active && !root.prism ? "captureScanAction" : ""
                            theme: root.theme
                            text: "整个显示器"
                            settingDescription: "将捕获范围设为所选显示器的整个画面。"
                            settingKey: "capture-fullscreen"
                            primary: !root.workbench.customRegion
                            enabled: root.workbench.hasProfile
                            Layout.fillWidth: true
                            onClicked: root.useFullScreen()
                        }
                        PrismButton {
                            objectName: root.theme.active && !root.prism ? "captureCustomAction" : ""
                            theme: root.theme
                            text: "自定义区域"
                            settingDescription: "框选或编辑像素值来设置区域，按显示器比例保存并随分辨率换算。"
                            settingKey: "capture-custom"
                            primary: root.workbench.customRegion
                            enabled: root.workbench.hasProfile
                            Layout.fillWidth: true
                            onClicked: root.selectRegion()
                        }
                    }

                    Rectangle {
                        visible: root.prism
                        color: root.theme.line
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        Layout.topMargin: root.compactForm ? 5 : 20
                        Layout.bottomMargin: root.compactForm ? 3 : 6
                    }
                    RowLayout {
                        visible: root.prism
                        Layout.fillWidth: true
                        Layout.bottomMargin: root.compactForm ? 2 : 5
                        Shared.ReadingFieldLabel {
                            theme: root.theme
                            title: "坐标微调"
                            Layout.fillWidth: false
                        }
                        Text {
                            text: "分辨率变化时，选区按比例缩放"
                            color: root.theme.textSoft
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 12
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                        Text {
                            text: "px"
                            color: root.theme.textSoft
                            font.family: root.theme.monoFont
                            font.pixelSize: 12
                        }
                    }

                    GridLayout {
                        objectName: root.theme.active ? ("captureRegionFields") : ""
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 12
                        rowSpacing: root.compactForm ? 6 : root.prism ? 8 : 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: root.compactForm ? 4 : 6

                            Shared.ReadingFieldLabel {
                                visible: root.prism
                                small: true
                                theme: root.theme
                                title: "左边界  X"
                                description: "设置自定义捕获区域的左侧位置。"
                                settingKey: "capture-left"
                            }
                            Shared.SettingLabel {
                                visible: !root.prism
                                theme: root.theme
                                title: "左边界"
                                meta: "PIXELS"
                                description: "设置自定义捕获区域的左侧位置。"
                                settingKey: "capture-left"
                            }
                            NumberStepper {
                                theme: root.theme
                                compact: true
                                accessibleName: "捕获区域左边界"
                                settingDescription: "设置自定义捕获区域的左侧位置。"
                                settingKey: "capture-left"
                                value: root.workbench.captureLeft
                                minimum: 0
                                maximum: Math.max(0, root.workbench.captureDisplayWidth - root.workbench.captureWidth)
                                stepSize: 10
                                suffix: "px"
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                Layout.preferredWidth: root.prism ? -1 : compactWidth
                                Layout.maximumWidth: root.prism ? Number.POSITIVE_INFINITY : compactWidth
                                onEdited: value => root.updateRegion("left", value)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: root.compactForm ? 4 : 6

                            Shared.ReadingFieldLabel {
                                visible: root.prism
                                small: true
                                theme: root.theme
                                title: "上边界  Y"
                                description: "设置自定义捕获区域的上侧位置。"
                                settingKey: "capture-top"
                            }
                            Shared.SettingLabel {
                                visible: !root.prism
                                theme: root.theme
                                title: "上边界"
                                meta: "PIXELS"
                                description: "设置自定义捕获区域的上侧位置。"
                                settingKey: "capture-top"
                            }
                            NumberStepper {
                                theme: root.theme
                                compact: true
                                accessibleName: "捕获区域上边界"
                                settingDescription: "设置自定义捕获区域的上侧位置。"
                                settingKey: "capture-top"
                                value: root.workbench.captureTop
                                minimum: 0
                                maximum: Math.max(0, root.workbench.captureDisplayHeight - root.workbench.captureHeight)
                                stepSize: 10
                                suffix: "px"
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                Layout.preferredWidth: root.prism ? -1 : compactWidth
                                Layout.maximumWidth: root.prism ? Number.POSITIVE_INFINITY : compactWidth
                                onEdited: value => root.updateRegion("top", value)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: root.compactForm ? 4 : 6

                            Shared.ReadingFieldLabel {
                                visible: root.prism
                                small: true
                                theme: root.theme
                                title: "宽度  W"
                                description: "设置自定义捕获区域的宽度。"
                                settingKey: "capture-width"
                            }
                            Shared.SettingLabel {
                                visible: !root.prism
                                theme: root.theme
                                title: "宽度"
                                meta: "PIXELS"
                                description: "设置自定义捕获区域的宽度。"
                                settingKey: "capture-width"
                            }
                            NumberStepper {
                                theme: root.theme
                                compact: true
                                accessibleName: "捕获区域宽度"
                                settingDescription: "设置自定义捕获区域的宽度。"
                                settingKey: "capture-width"
                                value: root.workbench.captureWidth
                                minimum: 1
                                maximum: Math.max(1, root.workbench.captureDisplayWidth - root.workbench.captureLeft)
                                stepSize: 10
                                suffix: "px"
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                Layout.preferredWidth: root.prism ? -1 : compactWidth
                                Layout.maximumWidth: root.prism ? Number.POSITIVE_INFINITY : compactWidth
                                onEdited: value => root.updateRegion("width", value)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: root.compactForm ? 4 : 6

                            Shared.ReadingFieldLabel {
                                visible: root.prism
                                small: true
                                theme: root.theme
                                title: "高度  H"
                                description: "设置自定义捕获区域的高度。"
                                settingKey: "capture-height"
                            }
                            Shared.SettingLabel {
                                visible: !root.prism
                                theme: root.theme
                                title: "高度"
                                meta: "PIXELS"
                                description: "设置自定义捕获区域的高度。"
                                settingKey: "capture-height"
                            }
                            NumberStepper {
                                theme: root.theme
                                compact: true
                                accessibleName: "捕获区域高度"
                                settingDescription: "设置自定义捕获区域的高度。"
                                settingKey: "capture-height"
                                value: root.workbench.captureHeight
                                minimum: 1
                                maximum: Math.max(1, root.workbench.captureDisplayHeight - root.workbench.captureTop)
                                stepSize: 10
                                suffix: "px"
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                Layout.preferredWidth: root.prism ? -1 : compactWidth
                                Layout.maximumWidth: root.prism ? Number.POSITIVE_INFINITY : compactWidth
                                onEdited: value => root.updateRegion("height", value)
                            }
                        }
                    }

                    PrismButton {
                        objectName: root.theme.active && root.prism ? "captureCustomAction" : ""
                        visible: root.prism
                        theme: root.theme
                        text: root.workbench.customRegion ? "重新框选区域" : "框选自定义区域"
                        settingDescription: "在所选显示器上拖动以框选捕获区域。"
                        settingKey: "capture-select"
                        primary: true
                        angular: true
                        enabled: root.workbench.hasProfile && root.workbench.monitorNames.length > 0
                        Layout.fillWidth: true
                        Layout.topMargin: root.compactForm ? 3 : 10
                        Layout.preferredHeight: 43
                        onClicked: root.selectRegion()
                    }
                }
            }
        }
    }
}
