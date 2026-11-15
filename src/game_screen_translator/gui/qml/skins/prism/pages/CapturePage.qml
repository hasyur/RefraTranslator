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
        spacing: 16

        PrismPanel {
            objectName: root.theme.active ? ("capturePrimaryPanel") : ""
            theme: root.theme
            motionRole: "primary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: 380

            ColumnLayout {
                anchors.fill: parent
                spacing: 16

                SectionHeader {
                    theme: root.theme
                    title: "屏幕预览"
                    Layout.fillWidth: true
                }

                Rectangle {
                    objectName: root.theme.active ? ("captureGeometrySurface") : ""
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: root.theme.panel
                    border.color: root.theme.line

                    Item {
                        id: geometryStage
                        objectName: root.theme.active ? ("captureGeometryStage") : ""
                        anchors.fill: parent
                        anchors.margins: 18

                        readonly property bool hasDisplaySize: root.workbench.captureDisplayWidth > 0
                            && root.workbench.captureDisplayHeight > 0
                        readonly property real displayRatio: hasDisplaySize
                            ? root.workbench.captureDisplayWidth / root.workbench.captureDisplayHeight
                            : 16 / 9
                        // Keep room for the dimensions above the display and the
                        // non-live note below it, even when the physical display
                        // is portrait and its fitted preview reaches the height cap.
                        readonly property real displayHeightLimit: Math.max(1, height - 48)

                        Rectangle {
                            id: captureDisplayOutline
                            objectName: root.theme.active ? ("captureDisplayOutline") : ""
                            anchors.centerIn: parent
                            width: Math.max(1, Math.min(
                                parent.width,
                                geometryStage.displayHeightLimit * geometryStage.displayRatio
                            ))
                            height: Math.max(1, Math.min(
                                geometryStage.displayHeightLimit,
                                parent.width / geometryStage.displayRatio
                            ))
                            color: root.theme.previewSurface
                            border.color: root.theme.lineStrong
                            border.width: 1
                        }

                        Rectangle {
                            parent: captureDisplayOutline
                            id: captureRegionPreview
                            objectName: root.theme.active ? ("captureRegionPreview") : ""
                            readonly property real scaledWidth: captureDisplayOutline.width
                                                                * root.workbench.captureWidth
                                                                / Math.max(1, root.workbench.captureDisplayWidth)
                            readonly property real scaledHeight: captureDisplayOutline.height
                                                                 * root.workbench.captureHeight
                                                                 / Math.max(1, root.workbench.captureDisplayHeight)
                            visible: root.workbench.customRegion
                                     && root.workbench.captureDisplayWidth > 0
                                     && root.workbench.captureDisplayHeight > 0
                            width: Math.min(captureDisplayOutline.width, Math.max(2, scaledWidth))
                            height: Math.min(captureDisplayOutline.height, Math.max(2, scaledHeight))
                            x: Math.max(0, Math.min(
                                captureDisplayOutline.width - width,
                                captureDisplayOutline.width * root.workbench.captureLeft
                                / Math.max(1, root.workbench.captureDisplayWidth)
                            ))
                            y: Math.max(0, Math.min(
                                captureDisplayOutline.height - height,
                                captureDisplayOutline.height * root.workbench.captureTop
                                / Math.max(1, root.workbench.captureDisplayHeight)
                            ))
                            color: Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.07)
                            border.color: root.theme.accent
                            border.width: 2
                        }

                        Text {
                            parent: captureDisplayOutline
                            anchors.centerIn: parent
                            text: root.workbench.customRegion ? root.workbench.captureSummary : "整个显示器"
                            color: root.theme.text
                            font.family: root.theme.monoFontFor(text)
                            font.pixelSize: 14
                        }

                        Text {
                            objectName: root.theme.active ? "captureDisplayDimensions" : ""
                            anchors.left: captureDisplayOutline.left
                            anchors.bottom: captureDisplayOutline.top
                            anchors.bottomMargin: 8
                            text: geometryStage.hasDisplaySize
                                  ? root.workbench.captureDisplayWidth + " × "
                                    + root.workbench.captureDisplayHeight
                                  : "显示器尺寸不可用"
                            color: root.theme.textDim
                            font.family: root.theme.monoFontFor(text)
                            font.pixelSize: 12
                        }

                        Text {
                            objectName: root.theme.active ? "capturePreviewNote" : ""
                            anchors.left: parent.left
                            anchors.bottom: parent.bottom
                            text: "按屏幕比例保存区域 · 预览非实时画面"
                            color: root.theme.textDim
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 12
                        }
                    }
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
            Layout.preferredWidth: 364
            Layout.minimumWidth: 364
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
                contentWidth: width
                contentHeight: form.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: PrismScrollBar { id: captureBar; theme: root.theme }

                FocusScrollGuard { flickable: captureFormScroll }

                ColumnLayout {
                    id: form
                    width: parent.width - captureBar.contentInset
                    spacing: 12

                    SectionHeader {
                        theme: root.theme
                        title: "捕获区域"
                    meta: root.workbench.settingsDirty ? "待应用 · px" : "已应用 · px"
                        Layout.fillWidth: true
                    }

                    SettingLabel {
                        theme: root.theme
                        title: "目标显示器"
                        description: "选择要捕获游戏画面的显示器。"
                        settingKey: "capture-monitor"
                    }
                    PrismComboBox {
                        theme: root.theme
                        accessibleName: "目标显示器"
                        settingDescription: "选择要捕获游戏画面的显示器。"
                        settingKey: "capture-monitor"
                        model: root.workbench.monitorNames
                        currentIndex: root.workbench.monitorIndex
                        enabled: root.workbench.hasProfile && model.length > 0
                        Layout.fillWidth: true
                        onActivated: index => root.workbench.setMonitorIndex(index)
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        PrismButton {
                            objectName: root.theme.active ? ("captureScanAction") : ""
                            theme: root.theme
                            text: "整个显示器"
                            settingDescription: "将捕获范围设为所选显示器的整个画面。"
                            settingKey: "capture-fullscreen"
                            primary: !root.workbench.customRegion
                            enabled: root.workbench.hasProfile
                            Layout.fillWidth: true
                            onClicked: {
                                root.workbench.useFullScreen()
                                root.visualAction("scan")
                            }
                        }
                        PrismButton {
                            objectName: root.theme.active ? ("captureCustomAction") : ""
                            theme: root.theme
                            text: "自定义区域"
                            settingDescription: "框选或编辑像素值来设置区域，按显示器比例保存并随分辨率换算。"
                            settingKey: "capture-custom"
                            primary: root.workbench.customRegion
                            enabled: root.workbench.hasProfile
                            Layout.fillWidth: true
                            onClicked: {
                                root.regionSelectionRequested = true
                                root.regionSelectionWasHidden = false
                                root.regionSelectionSaved = false
                                root.workbench.selectRegion()
                            }
                        }
                    }

                    GridLayout {
                        objectName: root.theme.active ? ("captureRegionFields") : ""
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 12
                        rowSpacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            SettingLabel {
                                theme: root.theme
                                title: "左边界"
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
                                suffix: ""
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                onEdited: value => root.updateRegion("left", value)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            SettingLabel {
                                theme: root.theme
                                title: "上边界"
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
                                suffix: ""
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                onEdited: value => root.updateRegion("top", value)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            SettingLabel {
                                theme: root.theme
                                title: "宽度"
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
                                suffix: ""
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                onEdited: value => root.updateRegion("width", value)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            SettingLabel {
                                theme: root.theme
                                title: "高度"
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
                                suffix: ""
                                enabled: root.workbench.hasProfile && root.workbench.customRegion
                                Layout.fillWidth: true
                                onEdited: value => root.updateRegion("height", value)
                            }
                        }
                    }

                }
            }
        }
    }
}
