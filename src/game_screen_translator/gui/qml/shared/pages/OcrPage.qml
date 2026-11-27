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
    readonly property bool prism: !theme.dohna
    readonly property int resultCount: workbench.lastRunOcrResults.length
    readonly property bool showResults: workbench.lastRunAvailable && (!prism || resultCount > 0)
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    signal visualAction(string action)
    property alias formScroll: ocrFormScroll

    RowLayout {
        anchors.fill: parent
        spacing: root.prism ? 0 : 16

        PrismPanel {
            objectName: root.theme.active ? ("ocrPrimaryPanel") : ""
            theme: root.theme
            motionRole: "primary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: root.prism ? 328 : 380

            ColumnLayout {
                anchors.fill: parent
                spacing: root.prism ? 25 : 16

                SectionHeader {
                    theme: root.theme
                    title: "识别输出"
                    englishTitle: root.prism ? "RESULTS" : ""
                    meta: root.prism ? "上次运行" : "RUNTIME VIEW"
                    Layout.fillWidth: true
                }

                UnavailableState {
                    objectName: root.theme.active && !root.prism ? "ocrLastRunUnavailable" : ""
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !root.prism && !root.workbench.lastRunAvailable
                    eyebrow: "LAST RUN OCR · UNAVAILABLE"
                    title: "尚无上次运行结果"
                    detail: root.workbench.lastRunStatus
                }

                Shared.ReadingEmptyState {
                    objectName: root.theme.active && root.prism ? "ocrLastRunUnavailable" : ""
                    visible: root.prism && !root.showResults
                    theme: root.theme
                    title: "尚无识别结果"
                    detail: root.workbench.hasProfile
                            ? "运行并结束一次翻译后，可在这里查看识别原文。"
                            : root.workbench.lastRunStatus
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.bottomMargin: 108
                }

                Flickable {
                    id: resultsList
                    objectName: root.theme.active ? "ocrLastRunList" : ""
                    visible: root.showResults
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: width
                    contentHeight: ocrLastRunColumn.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: Shared.PrismScrollBar { id: resultsBar; theme: root.theme }

                    ColumnLayout {
                        id: ocrLastRunColumn
                        width: resultsList.width - (root.prism && resultsBar.visible ? resultsBar.contentInset : 0)
                        spacing: root.prism ? 0 : 8

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.topMargin: root.prism ? 8 : 0
                            Layout.leftMargin: root.prism ? 6 : 0
                            Layout.rightMargin: root.prism ? 6 : 0
                            Text {
                                text: root.prism
                                      ? root.workbench.lastRunStatus + " · " + root.resultCount + " 条识别结果"
                                      : root.workbench.lastRunStatus
                                color: root.prism ? root.theme.textSoft : root.theme.accentText
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: root.prism
                                text: "置信度"
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                            }
                        }
                        Repeater {
                            model: root.workbench.lastRunOcrResults
                            Rectangle {
                                required property var modelData
                                id: result
                                Layout.fillWidth: true
                                Layout.leftMargin: root.prism ? 6 : 0
                                Layout.rightMargin: root.prism ? 6 : 0
                                implicitHeight: root.prism ? Math.max(130, resultContent.implicitHeight + 44) : 68
                                color: "transparent"
                                border.color: root.theme.line
                                border.width: root.prism ? 0 : 1

                                Rectangle {
                                    visible: root.prism
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    height: 1
                                    color: root.theme.line
                                }

                                ColumnLayout {
                                    id: resultContent
                                    anchors.fill: parent
                                    anchors.leftMargin: root.prism ? 0 : 10
                                    anchors.rightMargin: root.prism ? 0 : 10
                                    anchors.topMargin: root.prism ? 25 : 10
                                    anchors.bottomMargin: root.prism ? 25 : 10
                                    spacing: root.prism ? 14 : 3

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 12
                                        Text {
                                            text: result.modelData.sourceText
                                            color: root.theme.text
                                            font.family: root.theme.uiFontFor(text)
                                            font.pixelSize: root.prism ? 25 : 16
                                            wrapMode: root.prism ? Text.Wrap : Text.NoWrap
                                            elide: root.prism ? Text.ElideNone : Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Text {
                                            visible: root.prism
                                            text: Number(result.modelData.confidence).toFixed(2)
                                            color: root.theme.accentText
                                            font.family: root.theme.displayFontFor(text)
                                            font.pixelSize: 27
                                            font.italic: true
                                            font.bold: true
                                            Layout.alignment: Qt.AlignTop
                                        }
                                    }
                                    Text {
                                        text: root.prism
                                              ? "位置   (" + result.modelData.left + ", " + result.modelData.top
                                                + ")  —  (" + result.modelData.right + ", " + result.modelData.bottom + ")"
                                              : "置信度 " + Number(result.modelData.confidence).toFixed(2)
                                                + " · 位置 " + result.modelData.left + "," + result.modelData.top
                                                + " — " + result.modelData.right + "," + result.modelData.bottom
                                        color: root.prism ? root.theme.textSoft : root.theme.textDim
                                        font.family: root.theme.monoFontFor(text)
                                        font.pixelSize: 12
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }
                    }
                }

                Text {
                    visible: !root.prism
                    text: "工作台只呈现控制器提供的状态；不会用示例字幕、置信度或耗时填充这里。"
                    color: root.theme.textDim
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
        }

        PrismPanel {
            objectName: root.theme.active ? ("ocrSecondaryPanel") : ""
            theme: root.theme
            raised: true
            motionRole: "secondary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            rightPadding: root.prism ? 9 : padding
            Layout.preferredWidth: root.prism ? 384 : 354
            Layout.minimumWidth: 320
            Layout.fillHeight: true

            Flickable {
                id: ocrFormScroll
                onContentYChanged: {
                    if (ocrScrollSync.active && !ocrScrollSync.restoring
                            && root.workbench.currentPage === "OCR")
                        root.appShell.rememberScrollPosition(
                            "OCR", "ocrSettings", contentY
                        )
                }
                Shared.ScrollPositionSync {
                    id: ocrScrollSync
                    appShell: root.appShell
                    flickable: ocrFormScroll
                    pageKey: "OCR"
                    scrollKey: "ocrSettings"
                    active: root.theme.active && root.visible
                            && root.workbench.currentPage === "OCR"
                }
                objectName: root.theme.active ? ("ocrSettingsScroll") : ""
                anchors.fill: parent
                contentWidth: width
                contentHeight: form.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: Shared.PrismScrollBar { id: ocrBar; theme: root.theme }

                Shared.FocusScrollGuard { flickable: ocrFormScroll }

                ColumnLayout {
                    id: form
                    width: parent.width - ocrBar.contentInset
                    spacing: 7

                    SectionHeader {
                        theme: root.theme
                        title: root.prism ? "识别设置" : "OCR 管线"
                        englishTitle: root.prism ? "SCAN" : ""
                        meta: root.prism ? "" : root.workbench.ocrStatus
                        Layout.fillWidth: true
                    }

                    Shared.ReadingFieldLabel {
                        visible: root.prism
                        theme: root.theme
                        title: "计算设备"
                        description: "选择用于文字识别的计算设备。"
                        settingKey: "ocr-device"
                        Layout.topMargin: 17
                    }
                    Shared.SettingLabel {
                        visible: !root.prism
                        theme: root.theme
                        title: "计算设备"
                        meta: "ISOLATED PROBE"
                        description: "选择用于文字识别的计算设备。"
                        settingKey: "ocr-device"
                    }
                    GridLayout {
                        columns: root.prism ? 2 : 1
                        columnSpacing: 8
                        rowSpacing: 7
                        Layout.fillWidth: true

                        PrismComboBox {
                            id: deviceSelector
                            theme: root.theme
                            accessibleName: "OCR 计算设备"
                            underline: root.prism
                            Layout.preferredHeight: root.prism ? 39 : implicitHeight
                            settingDescription: "选择用于文字识别的计算设备。"
                            settingKey: "ocr-device"
                            model: root.workbench.ocrDeviceNames
                            itemEnabled: root.workbench.ocrDeviceAvailability
                            currentIndex: Math.max(0, root.workbench.ocrDeviceValues.indexOf(root.workbench.ocrDevice))
                            displayText: root.prism && !currentText.length ? root.workbench.ocrDevice.toUpperCase() : currentText
                            enabled: model.length > 0
                            Layout.fillWidth: true
                            onActivated: index => {
                                if (index >= 0 && index < root.workbench.ocrDeviceValues.length) {
                                    root.workbench.setOcrDevice(root.workbench.ocrDeviceValues[index])
                                    root.visualAction("focus")
                                }
                            }
                        }
                        PrismButton {
                            objectName: root.theme.active ? ("ocrProbeAction") : ""
                            theme: root.theme
                            text: "重新探测设备"
                            primary: root.prism
                            angular: root.prism
                            Layout.preferredWidth: root.prism ? 154 : -1
                            Layout.preferredHeight: root.prism ? 39 : implicitHeight
                            Layout.fillWidth: !root.prism
                            onClicked: {
                                root.workbench.probeOcrDevices()
                                root.visualAction("focus")
                            }
                        }
                    }

                    Rectangle {
                        visible: !root.prism
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.theme.line
                    }

                    Shared.ReadingFieldLabel {
                        visible: root.prism
                        theme: root.theme
                        title: "检测质量"
                        meta: root.workbench.detectionQualitySummary.split(" · ").pop()
                        description: "选择文字检测的质量档位。"
                        settingKey: "ocr-quality"
                        Layout.topMargin: 24
                    }
                    Shared.SettingLabel {
                        visible: !root.prism
                        theme: root.theme
                        title: "检测质量"
                        meta: root.workbench.detectionQualitySummary
                        description: "选择文字检测的质量档位。"
                        settingKey: "ocr-quality"
                    }
                    PrismSlider {
                        id: ocrQualitySlider
                        objectName: root.theme.active ? ("ocrQualitySlider") : ""
                        property bool changedDuringGesture: false
                        theme: root.theme
                        accessibleName: "OCR 检测质量"
                        settingDescription: "选择文字检测的质量档位。"
                        settingKey: "ocr-quality"
                        Layout.topMargin: root.prism ? 4 : 0
                        from: 0
                        to: Math.max(0, root.workbench.detectionQualityNames.length - 1)
                        stepSize: 1
                        value: root.workbench.detectionQualityIndex
                        Layout.fillWidth: true
                        onMoved: {
                            root.workbench.setDetectionQualityIndex(Math.round(value))
                            if (pressed)
                                changedDuringGesture = true
                        }
                        onPressedChanged: {
                            if (pressed) {
                                changedDuringGesture = false
                            } else if (changedDuringGesture) {
                                changedDuringGesture = false
                                root.visualAction("focus")
                            }
                        }
                    }
                    Item {
                        id: qualityLabels
                        visible: root.prism
                        Layout.fillWidth: true
                        Layout.preferredHeight: 20
                        Layout.topMargin: -5

                        Repeater {
                            model: root.workbench.detectionQualityNames
                            Text {
                                required property int index
                                required property var modelData
                                readonly property int lastIndex: root.workbench.detectionQualityNames.length - 1
                                x: (ocrQualitySlider.leftPadding + ocrQualitySlider.handle.width / 2)
                                   + (qualityLabels.width - ocrQualitySlider.leftPadding - ocrQualitySlider.rightPadding
                                      - ocrQualitySlider.handle.width) * index / Math.max(1, lastIndex) - width / 2
                                text: String(modelData)
                                color: index === root.workbench.detectionQualityIndex
                                       ? root.theme.accentText : root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                            }
                        }
                    }
                    RowLayout {
                        visible: !root.prism
                        Layout.fillWidth: true
                        spacing: 7
                        Repeater {
                            model: root.workbench.detectionQualityNames
                            Text {
                                required property int index
                                required property var modelData
                                text: String(modelData)
                                color: index === root.workbench.detectionQualityIndex
                                       ? root.theme.accentText : root.theme.textDim
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                horizontalAlignment: Text.AlignHCenter
                                Layout.fillWidth: true
                            }
                        }
                    }

                    Rectangle {
                        visible: root.prism
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        Layout.topMargin: 12
                        Layout.bottomMargin: 3
                        color: root.theme.line
                    }
                    PrismToggle {
                        theme: root.theme
                        text: "启用文本过滤"
                        settingDescription: "启用后按源语言规则跳过纯数字、符号和不符合翻译条件的文字。"
                        settingKey: "ocr-filter"
                        trailingIndicator: root.prism
                        Layout.preferredHeight: root.prism ? 35 : implicitHeight
                        checked: root.workbench.ocrFilterEnabled
                        Layout.fillWidth: true
                        onToggled: {
                            root.workbench.setOcrFilterEnabled(checked)
                            root.visualAction("focus")
                        }
                    }
                    PrismToggle {
                        objectName: root.theme.active ? "translateHanOnlyToggle" : ""
                        theme: root.theme
                        text: "翻译仅含汉字的日文"
                        settingDescription: "也翻译没有假名的日文，如装备名和地名。可能误翻画面上原有的中文。仅在启用文本过滤时生效。"
                        settingKey: "ocr-han-only"
                        trailingIndicator: root.prism
                        Layout.preferredHeight: root.prism ? 35 : implicitHeight
                        checked: root.workbench.ocrTranslateHanOnly
                        visible: root.workbench.ocrIsJapanese
                        enabled: root.workbench.ocrFilterEnabled
                        Layout.fillWidth: true
                        onToggled: {
                            root.workbench.setOcrTranslateHanOnly(checked)
                            root.visualAction("focus")
                        }
                    }
                    PrismToggle {
                        objectName: root.theme.active ? ("textMergeToggle") : ""
                        theme: root.theme
                        text: root.workbench.textMergeAllowed ? "合并相邻文本块" : "合并文本块（当前质量不可用）"
                        settingDescription: "启用后合并相邻的识别文字块。"
                        settingKey: "ocr-merge"
                        trailingIndicator: root.prism
                        Layout.preferredHeight: root.prism ? 35 : implicitHeight
                        checked: root.workbench.ocrMergeEnabled
                        enabled: root.workbench.textMergeAllowed
                        Layout.fillWidth: true
                        onToggled: {
                            root.workbench.setOcrMergeEnabled(checked)
                            root.visualAction("focus")
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        Layout.topMargin: root.prism ? 12 : 0
                        Layout.bottomMargin: root.prism ? 7 : 0
                        color: root.theme.line
                    }

                    Shared.ReadingFieldLabel {
                        visible: root.prism
                        theme: root.theme
                        title: "触发方式"
                        description: "原生沿用整区扫描；动态 ROI 持续按变化更新；鼠标触发按需处理以减少 GPU 运行时间。"
                        settingKey: "ocr-trigger-method"
                    }
                    Shared.SettingLabel {
                        visible: !root.prism
                        theme: root.theme
                        title: "触发方式"
                        meta: "RUN MODE"
                        description: "原生沿用整区扫描；动态 ROI 持续按变化更新；鼠标触发按需处理以减少 GPU 运行时间。"
                        settingKey: "ocr-trigger-method"
                    }
                    PrismComboBox {
                        objectName: root.theme.active ? ("triggerMethodSelector") : ""
                        theme: root.theme
                        accessibleName: "触发方式"
                        underline: root.prism
                        Layout.preferredHeight: root.prism ? 39 : implicitHeight
                        settingDescription: "选择原生、动态 ROI 或鼠标触发。停止翻译后可更改。"
                        settingKey: "ocr-trigger-method"
                        model: ["原生", "动态 ROI", "鼠标触发"]
                        currentIndex: root.workbench.triggerMethodIndex
                        enabled: !root.workbench.running
                        Layout.fillWidth: true
                        onActivated: index => {
                            root.workbench.setTriggerMethodIndex(index)
                            root.visualAction("focus")
                        }
                    }
                    Text {
                        objectName: root.theme.active ? ("triggerMethodDescription") : ""
                        visible: root.workbench.triggerMethodIndex === 2
                        text: "鼠标移动后停稳时更新所选区域，完成后等待下次触发。轻微移动不重复触发，可能错过短暂字幕。"
                        color: root.theme.textDim
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    ColumnLayout {
                        objectName: root.theme.active ? ("mouseDwellSettings") : ""
                        visible: root.workbench.triggerMethodIndex === 2
                        spacing: 7
                        Layout.fillWidth: true
                        Shared.SettingLabel {
                            theme: root.theme
                            title: "鼠标停稳等待"
                            meta: "0—10000 MS"
                            description: "鼠标移动后保持静止多久才开始识别；0 表示不增加等待。"
                            settingKey: "ocr-mouse-dwell"
                        }
                        NumberStepper {
                            objectName: root.theme.active ? ("mouseDwellMsStepper") : ""
                            theme: root.theme
                            accessibleName: "鼠标停稳等待时间"
                            settingDescription: "鼠标停稳后再等待指定毫秒数开始识别。"
                            settingKey: "ocr-mouse-dwell"
                            minimum: 0
                            maximum: 10000
                            stepSize: 50
                            suffix: "ms"
                            value: root.workbench.mouseDwellMs
                            enabled: !root.workbench.running
                            Layout.fillWidth: true
                            onEdited: value => root.workbench.setMouseDwellMs(value)
                        }
                    }
                }
            }
        }
    }
}
