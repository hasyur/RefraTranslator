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

    readonly property bool compact: width < 750 || height < 570
    property bool historyExpanded: false

    Flickable {
        id: scroll
        objectName: root.theme.active ? "cachePageScroll" : ""
        anchors.fill: parent
        anchors.rightMargin: -bar.contentInset
        contentWidth: width
        contentHeight: editorial.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Shared.PrismScrollBar { id: bar; theme: root.theme }
        Shared.FocusScrollGuard { flickable: scroll }

        ColumnLayout {
            id: editorial
            objectName: root.theme.active ? "cachePrimaryPanel" : ""
            width: scroll.width - bar.contentInset
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: root.compact ? 53 : 69

                Text {
                    text: "人工修订"
                    color: "#211b27"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: root.compact ? 27 : 33
                    font.weight: Font.Black
                    Layout.fillWidth: true
                }

                DohnaOutputAction {
                    objectName: root.theme.active ? "cacheRippleAction" : ""
                    theme: root.theme
                    text: "刷新统计"
                    enabled: root.workbench.hasProfile
                    onClicked: {
                        root.workbench.refreshStats()
                        root.visualAction("ripple")
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: "#211b27" }

            RowLayout {
                id: metrics
                objectName: root.theme.active ? "cacheSummaryMetrics" : ""
                visible: root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.preferredHeight: root.compact ? 91 : 122
                spacing: 8

                Repeater {
                    model: [
                        {"label": "模型缓存", "value": root.workbench.automaticEntries},
                        {"label": "缓存命中", "value": root.workbench.automaticHits},
                        {"label": "人工修订", "value": root.workbench.manualCorrections},
                        {"label": "修订命中", "value": root.workbench.manualHits}
                    ]

                    ColumnLayout {
                        id: card
                        objectName: root.theme.active ? "cacheMetricCard" : ""
                        required property var modelData
                        required property int index
                        Layout.alignment: Qt.AlignVCenter
                        Layout.fillWidth: !root.compact || index !== 3
                        Layout.preferredWidth: root.compact && index === 3
                                               ? Math.max(metricLabel.implicitWidth,
                                                          Math.min(metricValue.implicitWidth, 158))
                                               : 1
                        Layout.minimumWidth: 0
                        spacing: root.compact ? 4 : 8

                        Text {
                            id: metricLabel
                            text: card.modelData.label
                            color: "#655e69"
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: root.compact ? 14 : 15
                        }

                        Text {
                            id: metricValue
                            objectName: root.theme.active ? "cacheMetricValue" : ""
                            text: String(card.modelData.value)
                            color: "#211b27"
                            font.family: root.theme.innerDisplayFont
                            font.weight: root.theme.innerDisplayWeight
                            font.pixelSize: root.compact ? 32 : 42
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: 12
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                    }
                }
            }

            Rectangle {
                visible: root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: "#211b27"
            }

            Text {
                objectName: root.theme.active ? "cacheLastRunUnavailable" : ""
                visible: !root.workbench.hasProfile
                text: "尚未选择配置。请在总览创建或选择配置后编辑人工修订。"
                color: "#655e69"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 15
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                Layout.topMargin: 15
            }

            Item {
                objectName: root.theme.active ? "cacheSecondaryPanel" : ""
                Layout.fillWidth: true
                Layout.topMargin: root.compact ? 19 : 34
                Layout.preferredHeight: 46 + Math.min(3, Math.max(1, corrections.entryCount))
                                        * corrections.correctionRowHeight
                                        + (root.compact ? 57 : 69)
                                        + (corrections.dirty || corrections.errorText.length > 0 ? 23 : 0)

                PairEditor {
                    id: corrections
                    objectName: root.theme.active ? "correctionsEditor" : ""
                    anchors.fill: parent
                    theme: root.theme
                    flatRows: true
                    correctionTable: true
                    compactTable: root.compact
                    initialEntries: root.workbench.correctionEntries
                    initialDirty: root.workbench.correctionsDirty
                    revisionKey: root.workbench.currentProfileId + ":" + root.workbench.profileRevision
                    sourceTitle: "识别原文"
                    targetTitle: "人工译文"
                    saveText: "保存人工修订"
                    settingDescription: "编辑当前游戏的识别原文与人工译文对应关系。"
                    settingKey: "cache-corrections"
                    enabled: root.workbench.hasProfile
                    onDraftChanged: entries => root.workbench.setCorrectionsDraft(entries)
                    onSaveRequested: entries => root.workbench.saveCorrections(entries)
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.topMargin: root.compact ? 17 : 27
                Layout.preferredHeight: 1
                color: "#211b27"
            }

            Button {
                id: disclosure
                objectName: root.theme.active ? "cacheToggleLastRun" : ""
                text: "上次运行缓存命中"
                Accessible.description: checked ? "收起上次运行缓存命中" : "展开上次运行缓存命中"
                checkable: true
                checked: root.historyExpanded
                enabled: root.workbench.hasProfile
                hoverEnabled: true
                padding: 0
                implicitHeight: root.compact ? 56 : 48
                Layout.fillWidth: true
                onToggled: root.historyExpanded = checked

                background: null

                contentItem: RowLayout {
                    Text {
                        text: disclosure.text
                        color: disclosure.enabled ? "#211b27" : root.theme.textDim
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 18
                        font.bold: true
                        font.underline: disclosure.activeFocus
                        Layout.fillWidth: true
                    }

                    Text {
                        text: disclosure.checked ? "收起 ⌃" : "展开 ﹀"
                        color: "#655e69"
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 14
                    }
                }
            }

            ColumnLayout {
                objectName: root.theme.active ? "cacheLastRunHits" : ""
                visible: root.historyExpanded && root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.bottomMargin: 12
                spacing: 8

                Text {
                    visible: !root.workbench.lastRunAvailable || root.workbench.lastRunCacheHits.length === 0
                    text: root.workbench.lastRunAvailable
                          ? "上次运行无自动缓存命中。"
                          : root.workbench.lastRunStatus
                    color: "#655e69"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 15
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }

                Repeater {
                    model: root.workbench.lastRunAvailable ? root.workbench.lastRunCacheHits : []

                    Rectangle {
                        id: hit
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: 47
                        color: "#eeeae6"

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 13
                            anchors.rightMargin: 13

                            Text {
                                objectName: root.theme.active ? "cacheHitSource" : ""
                                // OCR lines stay a single scannable result row.
                                text: String(hit.modelData.sourceText).replace(/\s+/g, " ").trim()
                                color: "#211b27"
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 15
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                            }

                            Text {
                                objectName: root.theme.active ? "cacheHitCount" : ""
                                text: String(hit.modelData.hits) + " 次"
                                color: root.theme.accentText
                                font.family: root.theme.monoFontFor(text)
                                font.pixelSize: 14
                            }
                        }
                    }
                }

                Text {
                    objectName: root.theme.active ? "cacheSummarySourceHint" : ""
                    text: "上方为当前配置的累计统计，此列表仅显示上次运行的命中。"
                    color: "#655e69"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
            }
        }
    }
}
