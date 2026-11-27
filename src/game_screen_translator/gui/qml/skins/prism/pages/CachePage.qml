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
    property bool correctionsExpanded: false
    signal visualAction(string action)

    readonly property bool hasRanking: workbench.hasProfile
                                       && workbench.lastRunAvailable
                                       && workbench.lastRunCacheHits.length > 0
    readonly property var countLocale: Qt.locale("zh_CN")

    function countText(count) {
        return Number(count).toLocaleString(countLocale, "f", 0)
    }

    Flickable {
        id: pageScroll
        objectName: root.theme.active ? "cachePageScroll" : ""
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: pageColumn.y + pageColumn.implicitHeight
                       + (root.correctionsExpanded ? 80 : 18)
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Shared.PrismScrollBar { id: pageScrollBar; theme: root.theme }

        ColumnLayout {
            id: pageColumn
            x: 12
            y: 8
            width: pageScroll.width - x - pageScrollBar.contentInset
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: 70
                spacing: 18

                Text {
                    text: "TOTAL"
                    color: root.theme.text
                    font.family: root.theme.displayFontFor(text)
                    font.pixelSize: 38
                    font.bold: true
                    font.italic: true
                }
                Text {
                    objectName: root.theme.active ? "cacheCumulativeLabel" : ""
                    text: "当前游戏累计"
                    color: root.theme.accentText
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 18
                    font.bold: true
                    Layout.fillWidth: true
                }
                PrismButton {
                    objectName: root.theme.active ? "cacheRefreshStatsButton" : ""
                    theme: root.theme
                    angular: true
                    text: "刷新统计"
                    enabled: root.workbench.hasProfile
                    Layout.preferredWidth: 138
                    onClicked: {
                        root.workbench.refreshStats()
                        root.visualAction("ripple")
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: root.theme.line
            }

            RowLayout {
                objectName: root.theme.active ? "cacheSummaryStrip" : ""
                visible: root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.preferredHeight: 118
                Layout.leftMargin: 3
                spacing: 12

                Repeater {
                    model: [
                        { label: "模型缓存", value: root.workbench.automaticEntries, unit: "条" },
                        { label: "缓存命中", value: root.workbench.automaticHits, unit: "次" },
                        { label: "人工修订", value: root.workbench.manualCorrections, unit: "条" },
                        { label: "修订命中", value: root.workbench.manualHits, unit: "次" }
                    ]

                    ColumnLayout {
                        objectName: root.theme.active ? "cacheMetric-" + index : ""
                        required property int index
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        spacing: 5

                        Text {
                            Layout.fillWidth: true
                            text: modelData.label
                            color: root.theme.textSoft
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 14
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            Text {
                                objectName: root.theme.active ? "cacheMetricValue-" + index : ""
                                text: root.countText(modelData.value)
                                color: index === 1 ? root.theme.accentText : root.theme.text
                                font.family: root.theme.displayFontFor(text)
                                font.pixelSize: 40
                                font.bold: true
                                font.italic: true
                                fontSizeMode: Text.HorizontalFit
                                minimumPixelSize: 14
                                elide: Text.ElideRight
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                Layout.maximumWidth: implicitWidth + 3
                            }
                            Text {
                                text: modelData.unit
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                Layout.alignment: Qt.AlignBottom
                                Layout.bottomMargin: 7
                            }
                            Item { Layout.fillWidth: true }
                        }
                    }
                }
            }

            Rectangle {
                visible: root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: root.theme.line
            }

            UnavailableState {
                objectName: root.theme.active ? "cacheNoProfileState" : ""
                theme: root.theme
                visible: !root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.preferredHeight: 118
                Layout.topMargin: 16
                eyebrow: "CACHE"
                title: "尚未选择游戏配置"
                detail: "请先在总览创建或选择游戏配置。"
            }

            Item {
                visible: root.workbench.hasProfile
                Layout.fillWidth: true
                Layout.preferredHeight: 56

                RowLayout {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 18

                    Text {
                        text: "TOP 5"
                        color: root.theme.text
                        font.family: root.theme.displayFontFor(text)
                        font.pixelSize: 32
                        font.bold: true
                        font.italic: true
                    }
                    Text {
                        objectName: root.theme.active ? "cacheRunRankingLabel" : ""
                        text: "上次运行命中"
                        color: root.theme.accentText
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 17
                        font.bold: true
                    }
                }

                Text {
                    visible: root.hasRanking
                    x: ranking.plotX
                    anchors.verticalCenter: parent.verticalCenter
                    text: "命中次数"
                    color: root.theme.textSoft
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                }
            }

            CacheRanking {
                id: ranking
                objectName: root.theme.active ? "cacheLastRunList" : ""
                theme: root.theme
                hits: root.workbench.lastRunCacheHits
                countLocale: root.countLocale
                visible: root.hasRanking
                Layout.fillWidth: true
            }

            UnavailableState {
                objectName: root.theme.active ? "cacheLastRunEmpty" : ""
                theme: root.theme
                visible: root.workbench.hasProfile && !root.hasRanking
                Layout.fillWidth: true
                Layout.preferredHeight: 118
                eyebrow: root.workbench.lastRunAvailable
                         ? "LAST RUN CACHE · EMPTY" : "LAST RUN CACHE · UNAVAILABLE"
                title: root.workbench.lastRunAvailable
                       ? "上次运行无自动缓存命中" : "尚无上次运行结果"
                detail: root.workbench.lastRunAvailable ? "" : root.workbench.lastRunStatus
            }

            PrismPanel {
                objectName: root.theme.active ? "cacheCorrectionsPanel" : ""
                theme: root.theme
                padding: 0
                motionRole: "primary"
                transitionSerial: root.transitionSerial
                motionEnabled: root.pageMotionEnabled && root.visible
                Layout.fillWidth: true
                Layout.preferredHeight: 78
                Layout.topMargin: 26

                Rectangle {
                    anchors.fill: parent
                    color: root.theme.workspaceRaised
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 15
                    anchors.rightMargin: 16
                    spacing: root.width > 820 ? 28 : 14

                    Text {
                        text: "人工修订"
                        color: root.theme.text
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 20
                        font.bold: true
                    }
                    Text {
                        objectName: root.theme.active ? "cacheSavedCorrectionCount" : ""
                        visible: root.workbench.hasProfile
                        text: root.countText(root.workbench.manualCorrections) + " 条已保存"
                        color: root.theme.textSoft
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                    }
                    Text {
                        objectName: root.theme.active ? "cacheCorrectionsCollapsedNote" : ""
                        visible: root.workbench.correctionsDirty
                        text: "有尚未保存的更改。"
                        color: root.theme.amber
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                        Layout.leftMargin: root.width > 820 ? 40 : 0
                    }
                    Item { Layout.fillWidth: true }
                    PrismButton {
                        objectName: root.theme.active ? "cacheCorrectionsExpandButton" : ""
                        theme: root.theme
                        angular: true
                        text: root.correctionsExpanded ? "收起" : "展开 / 添加"
                        enabled: root.workbench.hasProfile
                        Layout.preferredWidth: 146
                        onClicked: root.correctionsExpanded = !root.correctionsExpanded
                    }
                }
            }

            PairEditor {
                objectName: root.theme.active ? "correctionsEditor" : ""
                theme: root.theme
                flatRows: true
                showDirtyNote: false
                visible: root.correctionsExpanded
                Layout.fillWidth: true
                Layout.topMargin: 18
                Layout.preferredHeight: 232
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
    }
}
