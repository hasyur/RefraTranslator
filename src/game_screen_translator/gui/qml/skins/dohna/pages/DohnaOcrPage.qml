pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    readonly property bool compact: height < 580
    property bool showHistory: false
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    property alias formScroll: ocrFormScroll
    signal visualAction(string action)

    component SettingRow: DohnaInputRow {
        theme: root.theme
        compact: root.compact
    }
    component SettingToggle: DohnaInputToggle {
        theme: root.theme
        compact: root.compact
        Layout.fillWidth: true
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 53

            RowLayout {
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.bottomMargin: root.compact ? 4 : 1
                spacing: root.compact ? 39 : 54

                DohnaInputTab {
                    objectName: root.theme.active ? "dohnaOcrSettingsTab" : ""
                    theme: root.theme
                    compact: root.compact
                    selected: !root.showHistory
                    text: "识别设置"
                    Layout.fillHeight: true
                    onClicked: root.showHistory = false
                }
                DohnaInputTab {
                    objectName: root.theme.active ? "dohnaOcrHistoryTab" : ""
                    theme: root.theme
                    compact: root.compact
                    selected: root.showHistory
                    text: "上次识别"
                    Layout.fillHeight: true
                    onClicked: root.showHistory = true
                }
            }

            Rectangle {
                anchors.bottom: parent.bottom
                width: parent.width
                height: 1
                color: root.theme.innerRule
            }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.showHistory ? 1 : 0

            DohnaInputScroll {
                id: ocrFormScroll
                objectName: root.theme.active ? "ocrSettingsScroll" : ""
                theme: root.theme
                appShell: root.appShell
                pageKey: "OCR"
                scrollKey: "ocrSettings"
                rememberPosition: root.workbench.currentPage === pageKey
                contentHeight: form.implicitHeight

                ColumnLayout {
                    id: form
                    width: ocrFormScroll.width - ocrFormScroll.contentInset
                    spacing: 0

                    SettingRow {
                        title: "计算设备"
                        labelWidth: form.width * (root.compact ? 0.25 : 0.27)
                        settingDescription: "选择用于文字识别的计算设备。"
                        settingKey: "ocr-device"

                        DohnaInputCombo {
                            objectName: root.theme.active ? "ocrDeviceSelector" : ""
                            theme: root.theme
                            accessibleName: "OCR 计算设备"
                            settingDescription: "选择用于文字识别的计算设备。"
                            settingKey: "ocr-device"
                            model: root.workbench.ocrDeviceNames
                            itemEnabled: root.workbench.ocrDeviceAvailability
                            currentIndex: Math.max(0, root.workbench.ocrDeviceValues.indexOf(root.workbench.ocrDevice))
                            displayText: currentText.length > 0 ? currentText : root.workbench.ocrDevice.toUpperCase()
                            enabled: count > 0
                            Layout.preferredWidth: form.width * 0.35
                            Layout.preferredHeight: 38
                            onActivated: index => {
                                if (index >= 0 && index < root.workbench.ocrDeviceValues.length) {
                                    root.workbench.setOcrDevice(root.workbench.ocrDeviceValues[index])
                                    root.visualAction("focus")
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        DohnaInputAction {
                            objectName: root.theme.active ? "ocrProbeAction" : ""
                            theme: root.theme
                            text: "重新探测设备 ↗"
                            link: true
                            Layout.rightMargin: 10
                            onClicked: {
                                root.workbench.probeOcrDevices()
                                root.visualAction("focus")
                            }
                        }
                    }

                    SettingRow {
                        title: "检测质量"
                        settingDescription: "选择文字检测的质量档位。"
                        settingKey: "ocr-quality"
                        Text {
                            objectName: root.theme.active ? "ocrQualitySummary" : ""
                            text: root.workbench.detectionQualitySummary
                            color: root.theme.innerMuted
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: root.compact ? 13 : 15
                            Layout.minimumWidth: implicitWidth
                        }
                        Item { Layout.fillWidth: true }
                        RowLayout {
                            spacing: 6
                            Repeater {
                                model: root.workbench.detectionQualityNames
                                DohnaInputAction {
                                    required property int index
                                    required property string modelData
                                    objectName: root.theme.active ? "ocrQualityPreset" + index : ""
                                    theme: root.theme
                                    text: index === 0 ? "快速" : modelData
                                    selected: index === root.workbench.detectionQualityIndex
                                    Layout.preferredWidth: 72
                                    onClicked: {
                                        root.workbench.setDetectionQualityIndex(index)
                                        root.visualAction("focus")
                                    }
                                }
                            }
                        }
                    }

                    SettingRow {
                        title: "触发方式"
                        settingDescription: "原生沿用整区扫描；动态 ROI 持续按变化更新；鼠标触发按需处理以减少 GPU 运行时间。"
                        settingKey: "ocr-trigger-method"
                        Item { Layout.fillWidth: true }
                        DohnaInputCombo {
                            objectName: root.theme.active ? "triggerMethodSelector" : ""
                            theme: root.theme
                            accessibleName: "触发方式"
                            settingDescription: "选择原生、动态 ROI 或鼠标触发。停止翻译后可更改。"
                            settingKey: "ocr-trigger-method"
                            model: ["原生", "动态 ROI", "鼠标触发"]
                            currentIndex: root.workbench.triggerMethodIndex
                            enabled: !root.workbench.running
                            Layout.preferredWidth: form.width * 0.35
                            Layout.preferredHeight: 38
                            onActivated: index => {
                                root.workbench.setTriggerMethodIndex(index)
                                root.visualAction("focus")
                            }
                        }
                    }

                    SettingToggle {
                        objectName: root.theme.active ? "ocrFilterToggle" : ""
                        text: "启用文本过滤"
                        settingDescription: "启用后按源语言规则跳过纯数字、符号和不符合翻译条件的文字。"
                        settingKey: "ocr-filter"
                        checked: root.workbench.ocrFilterEnabled
                        onToggled: {
                            root.workbench.setOcrFilterEnabled(checked)
                            root.visualAction("focus")
                        }
                    }
                    SettingToggle {
                        objectName: root.theme.active ? "translateHanOnlyToggle" : ""
                        text: "翻译仅含汉字的日文"
                        settingDescription: "也翻译没有假名的日文，如装备名和地名。可能误翻画面上原有的中文。仅在启用文本过滤时生效。"
                        settingKey: "ocr-han-only"
                        checked: root.workbench.ocrTranslateHanOnly
                        visible: root.workbench.ocrIsJapanese
                        enabled: root.workbench.ocrFilterEnabled
                        onToggled: {
                            root.workbench.setOcrTranslateHanOnly(checked)
                            root.visualAction("focus")
                        }
                    }
                    SettingToggle {
                        objectName: root.theme.active ? "textMergeToggle" : ""
                        text: root.workbench.textMergeAllowed ? "合并相邻文本块" : "合并文本块（当前质量不可用）"
                        settingDescription: "启用后合并相邻的识别文字块。"
                        settingKey: "ocr-merge"
                        checked: root.workbench.ocrMergeEnabled
                        enabled: root.workbench.textMergeAllowed
                        onToggled: {
                            root.workbench.setOcrMergeEnabled(checked)
                            root.visualAction("focus")
                        }
                    }

                    SettingRow {
                        objectName: root.theme.active ? "mouseDwellSettings" : ""
                        visible: root.workbench.triggerMethodIndex === 2
                        title: "鼠标停稳等待"
                        settingDescription: "鼠标移动后保持静止多久才开始识别；0 表示不增加等待。"
                        settingKey: "ocr-mouse-dwell"
                        Item { Layout.fillWidth: true }
                        DohnaInputStepper {
                            objectName: root.theme.active ? "mouseDwellMsStepper" : ""
                            theme: root.theme
                            accessibleName: "鼠标停稳等待时间"
                            settingDescription: "鼠标停稳后再等待指定毫秒数开始识别。"
                            settingKey: "ocr-mouse-dwell"
                            minimum: 0
                            maximum: 10000
                            stepSize: 50
                            suffix: "ms"
                            Layout.preferredWidth: 170
                            value: root.workbench.mouseDwellMs
                            enabled: !root.workbench.running
                            onEdited: value => root.workbench.setMouseDwellMs(value)
                        }
                    }
                    Text {
                        objectName: root.theme.active ? "triggerMethodDescription" : ""
                        visible: root.workbench.triggerMethodIndex === 2
                        text: "鼠标移动后停稳时更新所选区域，完成后等待下次触发。轻微移动不重复触发，可能错过短暂字幕。"
                        color: root.theme.innerMuted
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                        Layout.topMargin: 12
                        Layout.bottomMargin: 2
                        Layout.fillWidth: true
                    }
                }
            }

            DohnaInputResults {
                theme: root.theme
                workbench: root.workbench
                translation: false
            }
        }
    }
}
