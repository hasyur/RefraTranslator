pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    property bool latencyExpanded: false
    property bool profileExpanded: false
    readonly property bool compact: width < 900
    readonly property int panelInset: compact ? 12 : 10
    readonly property bool latencyTab: tabs.currentIndex === 0
    readonly property bool detailsOpen: latencyTab ? latencyExpanded : profileExpanded
    readonly property int rescanMaximumMs: 60000
    readonly property bool presented: theme.active && visible && workbench.currentPage === "SETTINGS"
    readonly property var diagnostics: workbench.latencyDiagnostics
    readonly property var profileSummary: workbench.profileDiagnosticSummary
    readonly property string scheduleMode: ["原生", "动态 ROI", "鼠标触发"][workbench.triggerMethodIndex]
    signal visualAction(string action)
    property alias scheduleScroll: scheduleFormScroll
    property alias profileDiagnosticScroll: profileScroll.contentItem
    property alias latencyDiagnosticScroll: logScroll.contentItem

    component ScheduleAdjustment: AbstractButton {
        id: button

        required property bool increase

        width: 35
        height: 34
        text: increase ? "+" : "−"
        focusPolicy: Qt.StrongFocus
        hoverEnabled: true
        opacity: enabled ? 1 : 0.35

        background: Rectangle {
            color: button.down ? root.theme.line
                               : button.hovered && button.enabled ? root.theme.workspaceRaised
                               : "transparent"
            border.width: button.activeFocus ? 1 : 0
            border.color: root.theme.accentText
        }
        contentItem: Item {
            Rectangle {
                anchors.centerIn: parent
                width: 12
                height: 2
                color: root.theme.text
            }
            Rectangle {
                anchors.centerIn: parent
                visible: button.increase
                width: 2
                height: 12
                color: root.theme.text
            }
        }
    }

    component ScheduleSetting: RowLayout {
        id: row

        required property string label
        required property string controlName
        property alias accessibleName: stepper.accessibleName
        property alias description: stepper.settingDescription
        property alias settingKey: stepper.settingKey
        property alias value: stepper.value
        property alias minimum: stepper.minimum
        property alias maximum: stepper.maximum
        property alias stepSize: stepper.stepSize
        property alias suffix: stepper.suffix
        signal edited(int value)

        Layout.fillWidth: true
        Layout.preferredHeight: root.compact ? 40 : 46

        Text {
            objectName: root.theme.active ? "prismSettingsScheduleLabel" : ""
            text: row.label
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 15
            color: root.theme.text
            Layout.fillWidth: true
        }

        Row {
            id: stepper
            property int value: 0
            property int minimum: 0
            property int maximum: 100
            property int stepSize: 1
            property string suffix: ""
            property string accessibleName: ""
            property string settingDescription: ""
            property string settingKey: ""

            objectName: root.theme.active ? row.controlName : ""
            spacing: 14

            function submit(candidate: int) {
                row.edited(Math.max(minimum, Math.min(maximum, candidate)))
                root.visualAction("calibrate")
            }

            TextField {
                id: editor

                objectName: root.theme.active ? "numberStepperEditor" : ""
                width: Math.max(104, Math.ceil(rescanValueMetrics.advanceWidth) + rightPadding + 2)
                height: 40
                leftPadding: 0
                rightPadding: suffixLabel.width + 7
                topPadding: 0
                bottomPadding: 0
                text: String(stepper.value)
                color: root.theme.text
                selectionColor: root.theme.accentText
                selectedTextColor: root.theme.white
                horizontalAlignment: TextInput.AlignRight
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                font.family: "Bahnschrift"
                font.pixelSize: 25
                font.weight: Font.DemiBold
                validator: IntValidator { bottom: stepper.minimum; top: stepper.maximum }
                Accessible.name: stepper.accessibleName

                function finishEditing() {
                    if (acceptableInput && text !== String(stepper.value))
                        stepper.submit(Number.fromLocaleString(Qt.locale(), text))
                    text = Qt.binding(() => String(stepper.value))
                }

                Keys.onReturnPressed: finishEditing()
                Keys.onEnterPressed: finishEditing()
                onActiveFocusChanged: {
                    if (!activeFocus)
                        finishEditing()
                }

                TextMetrics {
                    id: rescanValueMetrics
                    font: editor.font
                    text: String(root.rescanMaximumMs)
                }

                background: Rectangle {
                    y: editor.height - height
                    implicitHeight: 1
                    height: editor.activeFocus ? 2 : 1
                    color: editor.activeFocus ? root.theme.accentText : root.theme.lineStrong
                }

                Text {
                    id: suffixLabel
                    objectName: root.theme.active ? "numberStepperSuffix" : ""
                    width: 25
                    anchors.right: parent.right
                    anchors.baseline: editor.baseline
                    text: stepper.suffix
                    color: root.theme.textSoft
                    font.family: root.theme.monoFontFor(text)
                    font.pixelSize: 13
                }
            }

            Rectangle {
                width: adjustments.implicitWidth
                height: adjustments.implicitHeight
                anchors.verticalCenter: parent.verticalCenter
                color: root.theme.inputTrack

                Row {
                    id: adjustments

                    ScheduleAdjustment {
                        objectName: root.theme.active ? "numberStepperDecrease" : ""
                        increase: false
                        enabled: stepper.value > stepper.minimum
                        Accessible.name: "减少" + stepper.accessibleName
                        onClicked: stepper.submit(stepper.value - stepper.stepSize)
                    }
                    Rectangle {
                        objectName: root.theme.active ? "numberStepperSeparator" : ""
                        anchors.verticalCenter: parent.verticalCenter
                        width: 1
                        height: 14
                        color: root.theme.line
                    }
                    ScheduleAdjustment {
                        objectName: root.theme.active ? "numberStepperIncrease" : ""
                        increase: true
                        enabled: stepper.value < stepper.maximum
                        Accessible.name: "增加" + stepper.accessibleName
                        onClicked: stepper.submit(stepper.value + stepper.stepSize)
                    }
                }
            }

            Shared.SettingHint {
                theme: root.theme
                target: stepper
                description: stepper.settingDescription
                settingKey: stepper.settingKey
            }
        }
    }

    component FormTitle: Text {
        color: root.theme.text
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 18
        font.weight: Font.DemiBold
    }

    component DiagnosticTab: TabButton {
        id: tab
        implicitWidth: contentItem.implicitWidth
        implicitHeight: 35
        padding: 0
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        background: Rectangle {
            anchors.bottom: parent.bottom
            height: 2
            width: parent.width
            color: root.theme.accentText
            visible: tab.checked || tab.activeFocus
        }
        contentItem: Text {
            text: tab.text
            color: tab.checked || tab.hovered ? root.theme.text : root.theme.textSoft
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 15
            font.weight: Font.DemiBold
            verticalAlignment: Text.AlignVCenter
        }
    }

    component DiagnosticScroll: ScrollView {
        id: scroll

        required property string scrollKey
        contentWidth: availableWidth
        clip: true
        rightPadding: scrollbar.contentInset
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical: Shared.PrismScrollBar {
            id: scrollbar
            theme: root.theme
            parent: scroll
            x: parent.width - width
            height: parent.height
        }

        Shared.ScrollPositionSync {
            id: sync
            appShell: root.appShell
            flickable: scroll.contentItem
            pageKey: "SETTINGS"
            scrollKey: scroll.scrollKey
            active: root.presented && scroll.visible
        }

        Connections {
            target: scroll.contentItem
            function onContentYChanged() {
                if (sync.active && !sync.restoring)
                    root.appShell.rememberScrollPosition("SETTINGS", scroll.scrollKey,
                                                        scroll.contentItem.contentY)
            }
        }

        WheelHandler {
            target: null
            onWheel: event => {
                const delta = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.angleDelta.y / 3
                if (delta === 0)
                    return
                const flickable = scroll.contentItem
                const maximum = Math.max(0, flickable.contentHeight - flickable.height)
                flickable.contentY = Math.max(0, Math.min(maximum, flickable.contentY - delta))
                event.accepted = true
            }
        }
    }

    component DiagnosticText: TextArea {
        readOnly: true
        selectByMouse: true
        color: root.theme.textSoft
        selectionColor: root.theme.accent
        selectedTextColor: root.theme.ink
        font.family: root.theme.monoFontFor(text)
        font.pixelSize: 12
        wrapMode: TextEdit.Wrap
        textFormat: TextEdit.PlainText
        background: null
    }

    Rectangle {
        anchors.fill: parent
        color: root.theme.workspaceSurface
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        PrismPanel {
            objectName: root.theme.active ? "settingsPrimaryPanel" : ""
            theme: root.theme
            padding: root.panelInset
            rightPadding: 12
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.fillWidth: true
            Layout.fillHeight: true

            ColumnLayout {
                anchors.fill: parent
                anchors.topMargin: root.compact ? 6 : 0
                spacing: 10

                SectionHeader {
                    theme: root.theme
                    englishTitle: "RUN"
                    title: "运行设置"
                    Layout.fillWidth: true
                    Layout.rightMargin: 10
                    Layout.preferredHeight: root.compact ? 48 : 50
                }

                Flickable {
                    id: scheduleFormScroll
                    objectName: root.theme.active ? "settingsFormScroll" : ""
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: width
                    contentHeight: scheduleForm.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: Shared.PrismScrollBar { id: scheduleBar; theme: root.theme }
                    onContentYChanged: {
                        if (scheduleScrollSync.active && !scheduleScrollSync.restoring)
                            root.appShell.rememberScrollPosition("SETTINGS", "scheduleForm", contentY)
                    }

                    Shared.ScrollPositionSync {
                        id: scheduleScrollSync
                        appShell: root.appShell
                        flickable: scheduleFormScroll
                        pageKey: "SETTINGS"
                        scrollKey: "scheduleForm"
                        active: root.presented
                    }

                    Shared.FocusScrollGuard { flickable: scheduleFormScroll }

                    ColumnLayout {
                        id: scheduleForm
                        width: scheduleFormScroll.width - Math.max(10, scheduleBar.contentInset)
                        spacing: root.compact ? 10 : 13

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: 6

                            FormTitle { text: "扫描调度" }

                            Item { Layout.fillWidth: true }

                            Text {
                                text: root.scheduleMode
                                color: root.theme.accentText
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                            }
                        }

                        Text {
                            visible: root.workbench.triggerMethodIndex === 2
                            text: "鼠标触发方式在 OCR 页设置，等待期间保留上次译文。"
                            color: root.theme.textSoft
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 13
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }

                        ScheduleSetting {
                            controlName: "settingsCalibrationStepper"
                            visible: root.workbench.triggerMethodIndex !== 2
                            label: "画面变化轮询"
                            accessibleName: "画面变化轮询频率"
                            description: "设置画面变化的检查频率。"
                            settingKey: "settings-poll-fps"
                            value: root.workbench.changePollFps
                            minimum: 1
                            maximum: 120
                            suffix: "fps"
                            onEdited: value => root.workbench.setChangePollFps(value)
                        }

                        ScheduleSetting {
                            controlName: "settingsClearAfterStepper"
                            visible: root.workbench.triggerMethodIndex !== 2
                            label: "字幕消失判定"
                            accessibleName: "字幕消失判定时间"
                            description: "设置字幕多久未更新后被判定为消失。"
                            settingKey: "settings-clear-after"
                            value: root.workbench.clearAfterMs
                            minimum: 50
                            maximum: 1000
                            stepSize: 50
                            suffix: "ms"
                            onEdited: value => root.workbench.setClearAfterMs(value)
                        }

                        RowLayout {
                            visible: root.workbench.triggerMethodIndex !== 2
                            Layout.fillWidth: true
                            Layout.preferredHeight: root.compact ? 40 : 46
                            spacing: 10

                            Text {
                                text: "字幕差异容错阈值"
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 15
                                color: root.theme.text
                                Layout.fillWidth: true
                            }

                            PrismSlider {
                                objectName: root.theme.active ? "settingsSubtitleRecheckSlider" : ""
                                theme: root.theme
                                accessibleName: "字幕差异容错阈值"
                                settingDescription: "匹配到的字幕文字差异不超过阈值时，保留译文并续期。超出阈值或未匹配时，按「字幕消失判定」等待，确认后的新字幕可提前替换。0% 只接受文字完全一致。"
                                settingKey: "settings-subtitle-recheck"
                                from: 0
                                to: 50
                                stepSize: 1
                                focusPolicy: Qt.StrongFocus
                                value: root.workbench.subtitleRecheckPercent
                                Layout.minimumWidth: 86
                                Layout.preferredWidth: 138
                                onMoved: root.workbench.setSubtitleRecheckPercent(Math.round(value))
                            }

                            Text {
                                objectName: root.theme.active ? "settingsSubtitleRecheckValue" : ""
                                text: root.workbench.subtitleRecheckPercent + "%"
                                font.family: root.theme.monoFontFor(text)
                                font.pixelSize: 15
                                color: root.theme.text
                                horizontalAlignment: Text.AlignRight
                                Layout.preferredWidth: 36
                            }
                        }

                        ColumnLayout {
                            objectName: root.theme.active ? "dynamicRoiSchedule" : ""
                            visible: root.workbench.dynamicRoiEnabled
                            Layout.fillWidth: true

                            ScheduleSetting {
                                controlName: "settingsRoiResponseStepper"
                                label: "ROI 响应目标"
                                accessibleName: "动态 ROI 响应目标"
                                description: "设置变化区域处理的目标响应时间。"
                                settingKey: "settings-roi-response"
                                value: root.workbench.roiResponseTargetMs
                                minimum: 100
                                maximum: 5000
                                stepSize: 50
                                suffix: "ms"
                                onEdited: value => root.workbench.setRoiResponseTargetMs(value)
                            }
                        }

                        ColumnLayout {
                            objectName: root.theme.active ? "fullFrameSchedule" : ""
                            visible: !root.workbench.dynamicRoiEnabled
                            Layout.fillWidth: true
                            spacing: root.compact ? 10 : 13

                            ScheduleSetting {
                                controlName: "settingsStableRescanStepper"
                                label: "稳定后复扫"
                                accessibleName: "稳定后复扫时间"
                                description: "设置画面稳定后再次检查的等待时间。"
                                settingKey: "settings-stable-rescan"
                                value: root.workbench.settleRescanMs
                                minimum: 0
                                maximum: root.rescanMaximumMs
                                stepSize: 100
                                suffix: "ms"
                                onEdited: value => root.workbench.setSettleRescanMs(value)
                            }

                            ScheduleSetting {
                                controlName: "settingsIdleRescanStepper"
                                label: "空闲复扫"
                                accessibleName: "空闲复扫时间"
                                description: "设置空闲时再次检查的等待时间。"
                                settingKey: "settings-idle-rescan"
                                value: root.workbench.idleRescanMs
                                minimum: 0
                                maximum: root.rescanMaximumMs
                                stepSize: 100
                                suffix: "ms"
                                onEdited: value => root.workbench.setIdleRescanMs(value)
                            }

                            ScheduleSetting {
                                controlName: "settingsOcrCooldownStepper"
                                label: "OCR 冷却"
                                accessibleName: "OCR 冷却时间"
                                description: "设置两次文字识别之间的最短等待时间。"
                                settingKey: "settings-ocr-cooldown"
                                value: root.workbench.ocrCooldownMs
                                minimum: 0
                                maximum: 10000
                                stepSize: 50
                                suffix: "ms"
                                onEdited: value => root.workbench.setOcrCooldownMs(value)
                            }
                        }

                        Text {
                            text: "保存后，下次运行生效。"
                            color: root.theme.textSoft
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 13
                            Layout.topMargin: 3
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 1
                            Layout.topMargin: 2
                            color: root.theme.line
                        }

                        ColumnLayout {
                            objectName: root.theme.active ? "settingsOutputGroup" : ""
                            Layout.fillWidth: true
                            Layout.topMargin: 10
                            spacing: root.compact ? 2 : 5

                            FormTitle {
                                text: "输出与调试"
                                Layout.bottomMargin: 10
                            }

                            PrismToggle {
                                objectName: root.theme.active ? "settingsDebugToggle" : ""
                                theme: root.theme
                                trailingIndicator: true
                                text: "下次运行显示调试边框"
                                settingDescription: "让下一次运行显示用于排查问题的边框。"
                                settingKey: "settings-debug-border"
                                checked: root.workbench.debugEnabled
                                Layout.fillWidth: true
                                Layout.preferredHeight: root.compact ? 36 : 42
                                onToggled: {
                                    root.workbench.setDebugEnabled(checked)
                                    root.visualAction("calibrate")
                                }
                            }

                            PrismToggle {
                                objectName: root.theme.active ? "settingsCalibrationAction" : ""
                                theme: root.theme
                                trailingIndicator: true
                                text: "启用 OBS 浏览器译文源"
                                settingDescription: "启用后提供可被 OBS 使用的译文页面。"
                                settingKey: "settings-browser-overlay"
                                checked: root.workbench.browserOverlayEnabled
                                Layout.fillWidth: true
                                Layout.preferredHeight: root.compact ? 36 : 42
                                onToggled: {
                                    root.workbench.setBrowserOverlayEnabled(checked)
                                    root.visualAction("calibrate")
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 12

                                Text {
                                    text: "源地址"
                                    color: root.theme.textSoft
                                    font.family: root.theme.uiFontFor(text)
                                    font.pixelSize: 13
                                }

                                PrismTextField {
                                    objectName: root.theme.active ? "settingsBrowserOverlayUrl" : ""
                                    theme: root.theme
                                    accessibleName: "OBS 浏览器译文源地址"
                                    text: root.workbench.browserOverlayUrl
                                    readOnly: true
                                    selectByMouse: true
                                    leftPadding: 0
                                    font.family: root.theme.monoFontFor(text)
                                    font.pixelSize: 13
                                    background: null
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 34
                                }
                            }
                        }
                    }
                }
            }
        }

        PrismPanel {
            objectName: root.theme.active ? "settingsSecondaryPanel" : ""
            theme: root.theme
            raised: true
            motionRole: "secondary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.preferredWidth: Math.max(362, Math.min(470, root.width * 0.405))
            Layout.fillHeight: true

            Rectangle {
                anchors.fill: parent
                anchors.margins: -22
                anchors.leftMargin: -21
                color: root.theme.workspaceRaised
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.topMargin: root.panelInset - 22
                anchors.bottomMargin: root.panelInset - 22
                spacing: 10

                SectionHeader {
                    theme: root.theme
                    englishTitle: "LOG"
                    title: "日志与诊断"
                    Layout.fillWidth: true
                    Layout.preferredHeight: root.compact ? 48 : 50
                }

                TabBar {
                    id: tabs
                    Layout.alignment: Qt.AlignLeft
                    spacing: 38
                    background: null

                    DiagnosticTab {
                        objectName: root.theme.active ? "prismSettingsLatencyTab" : ""
                        text: "最近延迟"
                    }
                    DiagnosticTab {
                        objectName: root.theme.active ? "prismSettingsProfileTab" : ""
                        text: "配置详情"
                    }
                }

                Item {
                    id: diagnosticViewport
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredHeight: overviewBody.implicitHeight
                    Layout.maximumHeight: root.detailsOpen ? Number.POSITIVE_INFINITY : overviewBody.implicitHeight

                    Flickable {
                        id: diagnosticOverview
                        anchors.fill: parent
                        visible: !root.detailsOpen
                        contentWidth: width
                        contentHeight: overviewBody.implicitHeight
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        onVisibleChanged: if (visible) contentY = 0
                        ScrollBar.vertical: Shared.PrismScrollBar {
                            id: overviewBar
                            theme: root.theme
                        }

                        ColumnLayout {
                            id: overviewBody
                            width: diagnosticOverview.width - overviewBar.contentInset
                            spacing: 9

                            Text {
                                objectName: root.theme.active ? "prismSettingsDiagnosticScope" : ""
                                text: root.latencyTab
                                      ? (root.diagnostics.available ? root.diagnostics.scope : root.diagnostics.status)
                                      : (root.workbench.hasProfile ? "当前游戏配置" : root.workbench.infoText)
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                                Layout.topMargin: 14
                            }

                            ColumnLayout {
                                visible: root.latencyTab
                                Layout.fillWidth: true
                                spacing: root.compact ? 6 : 12

                                Repeater {
                                    model: [
                                        { title: "OCR 计算", context: "最近一次扫描", value: root.diagnostics.recentOcr },
                                        { title: "LLM 请求", context: "最近一次翻译批次", value: root.diagnostics.recentLlm },
                                        { title: "扫描流程 P95",
                                          context: root.diagnostics.scanP95Kind
                                                   ? root.diagnostics.scanP95Kind + "统计窗口" : "统计窗口",
                                          value: root.diagnostics.scanP95 }
                                    ]

                                    ColumnLayout {
                                        id: metric
                                        required property var modelData
                                        required property int index
                                        Layout.fillWidth: true
                                        spacing: 0

                                        RowLayout {
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: root.compact ? 61 : 75

                                            ColumnLayout {
                                                spacing: 4

                                                Text {
                                                    text: metric.modelData.title
                                                    color: root.theme.text
                                                    font.family: root.theme.uiFontFor(text)
                                                    font.pixelSize: 15
                                                    font.weight: Font.DemiBold
                                                }
                                                Text {
                                                    text: metric.modelData.context
                                                    color: root.theme.textSoft
                                                    font.family: root.theme.uiFontFor(text)
                                                    font.pixelSize: 12
                                                }
                                            }

                                            Text {
                                                objectName: root.theme.active ? "prismSettingsMetric" + metric.index : ""
                                                Layout.fillWidth: true
                                                horizontalAlignment: Text.AlignRight
                                                text: metric.modelData.value.length
                                                      ? metric.modelData.value.replace(/(\d)(ms|s)$/, "$1 $2") : "—"
                                                color: metric.index === 0 ? root.theme.accentText : root.theme.text
                                                font.family: root.theme.displayFontFor(text)
                                                font.pixelSize: text === "缓存命中" ? 18 : root.compact ? 26 : 32
                                                font.bold: true
                                                font.italic: text !== "缓存命中"
                                            }
                                        }

                                        Rectangle {
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: 1
                                            color: root.theme.line
                                        }
                                    }
                                }
                            }

                            ColumnLayout {
                                visible: !root.latencyTab && root.workbench.hasProfile
                                Layout.fillWidth: true
                                spacing: 0

                                Repeater {
                                    model: root.workbench.hasProfile ? [
                                        { title: "配置名称", value: root.profileSummary.name },
                                        { title: "内部 ID", value: root.profileSummary.id },
                                        { title: "显示器", value: root.profileSummary.monitor },
                                        { title: "字幕区域", value: root.profileSummary.region },
                                        { title: "配置提示词", value: root.profileSummary.prompt }
                                    ] : []

                                    RowLayout {
                                        id: field
                                        required property var modelData
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: root.compact ? 39 : 53
                                        spacing: 13

                                        Text {
                                            text: field.modelData.title
                                            color: root.theme.textSoft
                                            font.family: root.theme.uiFontFor(text)
                                            font.pixelSize: 14
                                        }
                                        Text {
                                            text: field.modelData.value
                                            color: root.theme.text
                                            font.family: root.theme.uiFontFor(text)
                                            font.pixelSize: 15
                                            font.weight: Font.DemiBold
                                            elide: Text.ElideRight
                                            horizontalAlignment: Text.AlignRight
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                        }
                                    }
                                }
                            }
                        }
                    }

                    DiagnosticScroll {
                        id: profileScroll
                        objectName: root.theme.active ? "settingsProfileScroll" : ""
                        anchors.fill: parent
                        visible: !root.latencyTab && root.profileExpanded
                        scrollKey: "profileDiagnostics"

                        DiagnosticText {
                            objectName: root.theme.active ? "settingsProfileDiagnostic" : ""
                            Accessible.name: "完整配置详情"
                            width: profileScroll.availableWidth
                            text: root.workbench.infoText
                        }
                    }

                    DiagnosticScroll {
                        id: logScroll
                        objectName: root.theme.active ? "settingsLatencyScroll" : ""
                        anchors.fill: parent
                        visible: root.latencyTab && root.latencyExpanded
                        scrollKey: "latencyDiagnostics"

                        ColumnLayout {
                            width: logScroll.availableWidth
                            spacing: 7

                            Text {
                                objectName: root.theme.active ? "settingsLatencyStatus" : ""
                                text: root.diagnostics.status
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            Shared.SettingLabel { theme: root.theme; title: "OCR 流程" }
                            DiagnosticText {
                                id: ocrText
                                objectName: root.theme.active ? "settingsOcrLatency" : ""
                                Accessible.name: "OCR 流程延迟"
                                text: root.diagnostics.ocr
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.max(34, ocrText.contentHeight + 8)
                            }
                            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: root.theme.line }

                            Shared.SettingLabel { theme: root.theme; title: "翻译流程" }
                            DiagnosticText {
                                id: translationText
                                objectName: root.theme.active ? "settingsTranslationLatency" : ""
                                Accessible.name: "翻译流程延迟"
                                text: root.diagnostics.translation
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.max(34, translationText.contentHeight + 8)
                            }
                            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: root.theme.line }

                            Shared.SettingLabel { theme: root.theme; title: "延迟汇总" }
                            DiagnosticText {
                                id: summaryText
                                objectName: root.theme.active ? "settingsLatencySummary" : ""
                                Accessible.name: "延迟汇总"
                                text: root.diagnostics.summary
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.max(34, summaryText.contentHeight + 8)
                            }
                        }
                    }
                }

                Button {
                    id: detailsButton
                    objectName: root.theme.active ? "prismSettingsDiagnosticDetails" : ""
                    text: root.detailsOpen ? "返回摘要"
                          : root.latencyTab ? "查看完整延迟记录" : "查看完整配置详情"
                    focusPolicy: Qt.StrongFocus
                    hoverEnabled: true
                    Layout.alignment: Qt.AlignLeft
                    padding: 0
                    implicitHeight: 22
                    background: null
                    contentItem: Text {
                        text: detailsButton.text
                        color: root.theme.accentText
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                        font.underline: detailsButton.hovered || detailsButton.activeFocus
                        verticalAlignment: Text.AlignVCenter
                    }

                    onClicked: {
                        if (root.latencyTab)
                            root.latencyExpanded = !root.latencyExpanded
                        else
                            root.profileExpanded = !root.profileExpanded
                    }
                }

                Item {
                    visible: !root.detailsOpen
                    Layout.fillHeight: true
                }

                PrismButton {
                    objectName: root.theme.active ? "settingsRefreshDiagnostics" : ""
                    theme: root.theme
                    text: "刷新诊断与统计"
                    angular: true
                    primary: true
                    enabled: root.workbench.hasProfile
                    Layout.fillWidth: true
                    onClicked: {
                        root.workbench.refreshStats()
                        root.visualAction("calibrate")
                    }
                }
            }
        }
    }
}
