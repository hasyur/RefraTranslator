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
    signal visualAction(string action)

    property int selectedTab: 0
    property alias scheduleScroll: scheduleFormScroll
    property alias profileDiagnosticScroll: profileScroll.contentItem
    property alias latencyDiagnosticScroll: logScroll.contentItem
    readonly property bool compact: width < 750 || height < 570
    readonly property bool mouseTrigger: workbench.triggerMethodIndex === 2
    readonly property var diagnostics: workbench.latencyDiagnostics

    function canRememberScroll(tab) {
        return workbench.currentPage === "SETTINGS" && workbench.skinPreference === "dohna"
            && selectedTab === tab && appShell.visible
    }

    component FormHeading: Text {
        color: "#211b27"
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: root.compact ? 18 : 22
        font.bold: true
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        wrapMode: Text.Wrap
    }

    component TimingRow: ColumnLayout {
        id: timing
        required property string title
        required property string controlName
        required property string accessibleName
        required property string description
        required property string settingKey
        required property string suffix
        required property int value
        required property int minimum
        required property int maximum
        property int stepSize: 1
        signal edited(int value)

        Layout.fillWidth: true
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: root.compact ? 83 : 121
            spacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                spacing: root.compact ? 3 : 8

                FormHeading { text: timing.title }
                Text {
                    text: timing.minimum + "–" + timing.maximum + " " + timing.suffix
                    color: "#655e69"
                    font.family: root.theme.monoFontFor(text)
                    font.pixelSize: 14
                }
            }

            DohnaScheduleStepper {
                objectName: root.theme.active ? timing.controlName : ""
                theme: root.theme
                compact: root.compact
                accessibleName: timing.accessibleName
                settingDescription: timing.description
                settingKey: timing.settingKey
                suffix: timing.suffix
                minimum: timing.minimum
                maximum: timing.maximum
                value: timing.value
                stepSize: timing.stepSize
                onEdited: value => {
                    timing.edited(value)
                    root.visualAction("calibrate")
                }
            }
        }

        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#ccc4c4" }
    }

    component OutputNote: RowLayout {
        id: note
        required property string text
        Layout.fillWidth: true
        Layout.fillHeight: false
        Layout.preferredHeight: Math.max(noteText.implicitHeight, root.compact ? 38 : 50)
        spacing: 14

        Rectangle {
            Layout.preferredWidth: 4
            Layout.fillHeight: true
            color: "#ff2589"
        }

        Text {
            id: noteText
            text: note.text
            color: "#211b27"
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 16
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
            verticalAlignment: Text.AlignVCenter
            Layout.fillWidth: true
        }
    }

    component DiagnosticText: TextArea {
        readOnly: true
        selectByMouse: true
        color: root.theme.textSoft
        selectionColor: root.theme.accent
        selectedTextColor: root.theme.ink
        font.family: root.theme.monoFontFor(text)
        font.pixelSize: 13
        wrapMode: TextEdit.Wrap
        background: null
    }

    component FormWheel: WheelHandler {
        required property Flickable flickable
        target: null
        onWheel: event => {
            const delta = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.angleDelta.y / 3
            const maximum = Math.max(0, flickable.contentHeight - flickable.height)
            if (delta === 0 || maximum === 0)
                return
            flickable.contentY = Math.max(0, Math.min(maximum, flickable.contentY - delta))
            event.accepted = true
        }
    }

    component DiagnosticScroll: ScrollView {
        id: viewport
        required property string scrollKey

        contentWidth: availableWidth
        clip: true
        Layout.fillWidth: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical: Shared.PrismScrollBar {
            id: bar
            theme: root.theme
            parent: viewport
            x: parent.width - width
            height: parent.height
        }
        rightPadding: bar.contentInset

        background: Rectangle {
            color: "transparent"
            border.color: "#ccc4c4"
        }

        Connections {
            target: viewport.contentItem
            function onContentYChanged() {
                if (root.canRememberScroll(2) && positionSync.active && !positionSync.restoring) {
                    root.appShell.rememberScrollPosition("SETTINGS", viewport.scrollKey,
                                                         viewport.contentItem.contentY)
                }
            }
        }
        Shared.ScrollPositionSync {
            id: positionSync
            appShell: root.appShell
            flickable: viewport.contentItem
            pageKey: "SETTINGS"
            scrollKey: viewport.scrollKey
            active: root.theme.active && viewport.visible && root.workbench.currentPage === "SETTINGS"
        }

        // The view owns wheel input across all of its selectable text.
        FormWheel { flickable: viewport.contentItem }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        DohnaOutputTabs {
            theme: root.theme
            compact: root.compact
            titles: ["扫描调度", "输出与调试", "日志与诊断"]
            tabNames: ["settingsScheduleTab", "settingsOutputTab", "settingsDiagnosticsTab"]
            currentIndex: root.selectedTab
            Layout.fillWidth: true
            onTabRequested: index => { root.selectedTab = index }
        }

        StackLayout {
            currentIndex: root.selectedTab
            Layout.fillWidth: true
            Layout.fillHeight: true

            Item {
                Flickable {
                    id: scheduleFormScroll
                    objectName: root.theme.active ? "settingsFormScroll" : ""
                    contentWidth: width
                    contentHeight: scheduleForm.implicitHeight
                    anchors.fill: parent
                    anchors.rightMargin: -scheduleBar.contentInset
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: Shared.PrismScrollBar { id: scheduleBar; theme: root.theme }
                    Shared.FocusScrollGuard { flickable: scheduleFormScroll }
                    FormWheel { flickable: scheduleFormScroll }

                    onContentYChanged: {
                        if (root.canRememberScroll(0) && scheduleScrollSync.active && !scheduleScrollSync.restoring)
                            root.appShell.rememberScrollPosition("SETTINGS", "scheduleForm", contentY)
                    }
                    Shared.ScrollPositionSync {
                        id: scheduleScrollSync
                        appShell: root.appShell
                        flickable: scheduleFormScroll
                        pageKey: "SETTINGS"
                        scrollKey: "scheduleForm"
                        active: root.theme.active && scheduleFormScroll.visible
                                && root.workbench.currentPage === "SETTINGS"
                    }

                    ColumnLayout {
                        id: scheduleForm
                        objectName: root.theme.active ? "settingsPrimaryPanel" : ""
                        width: scheduleFormScroll.width - scheduleBar.contentInset
                        spacing: 0

                        Text {
                            text: root.mouseTrigger
                                  ? "触发方式在「文字识别」中选择。鼠标模式在触发时处理 ROI，等待期间保留上次译文。"
                                  : "触发方式在「文字识别」中选择。"
                            color: "#655e69"
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 15
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                            Layout.topMargin: root.compact ? 20 : 31
                            Layout.bottomMargin: root.compact ? 19 : 25
                        }

                        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#211b27" }

                        TimingRow {
                            visible: !root.mouseTrigger
                            controlName: "settingsCalibrationStepper"
                            title: "画面变化轮询"
                            accessibleName: "画面变化轮询频率"
                            description: "设置画面变化的检查频率。"
                            settingKey: "settings-poll-fps"
                            value: root.workbench.changePollFps
                            minimum: 1
                            maximum: 120
                            suffix: "fps"
                            onEdited: value => root.workbench.setChangePollFps(value)
                        }

                        TimingRow {
                            visible: !root.mouseTrigger
                            controlName: "settingsClearAfterStepper"
                            title: "字幕消失判定"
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

                        ColumnLayout {
                            visible: !root.mouseTrigger
                            Layout.fillWidth: true
                            spacing: 0

                            RowLayout {
                                Layout.fillWidth: true
                                Layout.preferredHeight: root.compact ? 83 : 121
                                spacing: 12

                                FormHeading { text: "字幕差异容错阈值" }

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
                                    Layout.preferredWidth: root.compact ? 138 : 168
                                    onMoved: root.workbench.setSubtitleRecheckPercent(Math.round(value))
                                }

                                Text {
                                    objectName: root.theme.active ? "settingsSubtitleRecheckValue" : ""
                                    text: root.workbench.subtitleRecheckPercent + "%"
                                    color: root.theme.innerInk
                                    font.family: root.theme.monoFontFor(text)
                                    font.pixelSize: root.compact ? 16 : 20
                                    font.bold: true
                                    horizontalAlignment: Text.AlignRight
                                    Layout.preferredWidth: root.compact ? 36 : 46
                                }
                            }

                            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#ccc4c4" }
                        }

                        TimingRow {
                            objectName: root.theme.active ? "dynamicRoiSchedule" : ""
                            visible: root.workbench.dynamicRoiEnabled
                            controlName: "settingsRoiResponseStepper"
                            title: "ROI 响应目标"
                            accessibleName: "ROI 响应目标"
                            description: "设置变化区域处理的目标响应时间。"
                            settingKey: "settings-roi-response"
                            value: root.workbench.roiResponseTargetMs
                            minimum: 100
                            maximum: 5000
                            stepSize: 50
                            suffix: "ms"
                            onEdited: value => root.workbench.setRoiResponseTargetMs(value)
                        }

                        ColumnLayout {
                            objectName: root.theme.active ? "fullFrameSchedule" : ""
                            visible: !root.workbench.dynamicRoiEnabled
                            Layout.fillWidth: true
                            spacing: 0

                            TimingRow {
                                controlName: "settingsStableRescanStepper"
                                title: "稳定后复扫"
                                accessibleName: "稳定后复扫时间"
                                description: "设置画面稳定后再次检查的等待时间。"
                                settingKey: "settings-stable-rescan"
                                value: root.workbench.settleRescanMs
                                minimum: 0
                                maximum: 60000
                                stepSize: 100
                                suffix: "ms"
                                onEdited: value => root.workbench.setSettleRescanMs(value)
                            }

                            TimingRow {
                                controlName: "settingsIdleRescanStepper"
                                title: "空闲复扫"
                                accessibleName: "空闲复扫时间"
                                description: "设置空闲时再次检查的等待时间。"
                                settingKey: "settings-idle-rescan"
                                value: root.workbench.idleRescanMs
                                minimum: 0
                                maximum: 60000
                                stepSize: 100
                                suffix: "ms"
                                onEdited: value => root.workbench.setIdleRescanMs(value)
                            }

                            TimingRow {
                                controlName: "settingsOcrCooldownStepper"
                                title: "OCR 冷却"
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

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 1
                            Layout.topMargin: -1
                            color: "#211b27"
                        }

                        OutputNote {
                            text: "调度参数保存后，在下一次运行生效。"
                            Layout.topMargin: root.compact ? 20 : 35
                            Layout.bottomMargin: 15
                        }
                    }
                }
            }

            ColumnLayout {
                objectName: root.theme.active ? "settingsOutputGroup" : ""
                spacing: 13

                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: root.compact ? 83 : 99
                    FormHeading { text: "下一次运行显示调试边框" }
                    DohnaOutputSwitch {
                        objectName: root.theme.active ? "settingsDebugToggle" : ""
                        theme: root.theme
                        Accessible.name: "下一次运行显示调试边框"
                        settingDescription: "让下一次运行显示用于排查问题的边框。"
                        settingKey: "settings-debug-border"
                        checked: root.workbench.debugEnabled
                        onToggled: {
                            root.workbench.setDebugEnabled(checked)
                            root.visualAction("calibrate")
                        }
                    }
                }

                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#ccc4c4" }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: root.compact ? 65 : 81
                    FormHeading { text: "OBS 浏览器译文源" }
                    DohnaOutputSwitch {
                        objectName: root.theme.active ? "settingsCalibrationAction" : ""
                        theme: root.theme
                        Accessible.name: "启用浏览器覆盖层"
                        text: "启用浏览器覆盖层"
                        settingDescription: "启用后提供可被 OBS 使用的译文页面。"
                        settingKey: "settings-browser-overlay"
                        checked: root.workbench.browserOverlayEnabled
                        onToggled: {
                            root.workbench.setBrowserOverlayEnabled(checked)
                            root.visualAction("calibrate")
                        }
                    }
                }

                TextField {
                    id: obsUrl
                    objectName: root.theme.active ? "settingsBrowserOverlayUrl" : ""
                    Accessible.name: "OBS 浏览器译文源"
                    text: root.workbench.browserOverlayUrl
                    readOnly: true
                    selectByMouse: true
                    color: "#211b27"
                    selectionColor: root.theme.accent
                    selectedTextColor: root.theme.ink
                    font.family: root.theme.monoFontFor(text)
                    font.pixelSize: 15
                    Layout.fillWidth: true
                    implicitHeight: 40
                    background: Rectangle {
                        color: "#eee9e6"
                        border.color: obsUrl.activeFocus ? root.theme.accentText : "transparent"
                    }
                }

                OutputNote {
                    text: "调试边框设置保存后，在下一次运行生效。"
                    Layout.topMargin: 12
                }

                Item { Layout.fillHeight: true }
            }

            ColumnLayout {
                objectName: root.theme.active ? "settingsSecondaryPanel" : ""
                spacing: 10

                Item { Layout.preferredHeight: 10 }

                FormHeading { text: "Profile 诊断" }

                DiagnosticScroll {
                    id: profileScroll
                    objectName: root.theme.active ? "settingsProfileScroll" : ""
                    scrollKey: "profileDiagnostics"
                    Layout.minimumHeight: 110
                    Layout.preferredHeight: 158
                    Layout.maximumHeight: 158

                    DiagnosticText {
                        objectName: root.theme.active ? "settingsProfileDiagnostic" : ""
                        Accessible.name: "Profile 诊断"
                        width: profileScroll.availableWidth
                        text: root.workbench.infoText
                        font.pixelSize: 12
                    }
                }

                FormHeading { text: "最近运行延迟 · " + root.diagnostics.scope }

                DiagnosticScroll {
                    id: logScroll
                    objectName: root.theme.active ? "settingsLatencyScroll" : ""
                    scrollKey: "latencyDiagnostics"
                    Layout.fillHeight: true
                    Layout.minimumHeight: 100
                    Layout.preferredHeight: 260

                    ColumnLayout {
                        width: logScroll.availableWidth
                        spacing: 8

                        Text {
                            objectName: root.theme.active ? "settingsLatencyStatus" : ""
                            text: root.diagnostics.status
                            color: root.theme.textDim
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 13
                            wrapMode: Text.Wrap
                            Layout.fillWidth: true
                        }
                        FormHeading { text: "OCR 流程" }
                        DiagnosticText {
                            objectName: root.theme.active ? "settingsOcrLatency" : ""
                            Accessible.name: "OCR 流程延迟"
                            text: root.diagnostics.ocr
                            Layout.fillWidth: true
                        }
                        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#ccc4c4" }
                        FormHeading { text: "翻译流程" }
                        DiagnosticText {
                            objectName: root.theme.active ? "settingsTranslationLatency" : ""
                            Accessible.name: "翻译流程延迟"
                            text: root.diagnostics.translation
                            Layout.fillWidth: true
                        }
                        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#ccc4c4" }
                        FormHeading { text: "延迟汇总" }
                        DiagnosticText {
                            objectName: root.theme.active ? "settingsLatencySummary" : ""
                            Accessible.name: "延迟汇总"
                            text: root.diagnostics.summary
                            Layout.fillWidth: true
                        }
                    }
                }

                DohnaOutputAction {
                    objectName: root.theme.active ? "settingsRefreshDiagnostics" : ""
                    theme: root.theme
                    text: "刷新诊断与统计"
                    enabled: root.workbench.hasProfile
                    Layout.alignment: Qt.AlignRight
                    onClicked: {
                        root.workbench.refreshStats()
                        root.visualAction("calibrate")
                    }
                }
            }
        }
    }
}
