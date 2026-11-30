pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property bool translation
    property bool compactPresentation: false
    readonly property var results: translation ? workbench.lastRunTranslationResults : workbench.lastRunOcrResults
    readonly property string resultKind: translation ? "翻译" : "识别"
    readonly property string resultPrefix: translation ? "translation" : "ocr"
    readonly property bool hasResults: workbench.lastRunAvailable && results.length > 0
    readonly property real resultsContentHeight: list.contentHeight

    ColumnLayout {
        objectName: root.theme.active ? root.resultPrefix + "LastRunUnavailable" : ""
        anchors.fill: parent
        anchors.topMargin: root.compactPresentation ? 0 : 22
        visible: !root.hasResults
        spacing: root.compactPresentation ? 5 : 9

        Text {
            text: "尚无" + root.resultKind + "结果"
            color: root.theme.innerInk
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: root.compactPresentation ? 16 : 21
            font.bold: true
        }
        Text {
            text: root.workbench.lastRunStatus
            color: root.theme.innerMuted
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 14
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Text {
            visible: root.workbench.hasProfile && !root.workbench.lastRunAvailable
            text: "运行并结束一次翻译后，可在这里查看" + (root.translation ? "原文和译文。" : "识别原文。")
            color: root.theme.innerMuted
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 14
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Item { Layout.fillHeight: true }
    }

    Flickable {
        id: list
        objectName: root.theme.active ? root.resultPrefix + "LastRunList" : ""
        anchors.fill: parent
        visible: root.hasResults
        contentWidth: width
        contentHeight: entries.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Shared.PrismScrollBar { id: bar; theme: root.theme }

        WheelHandler {
            enabled: root.compactPresentation && list.contentHeight > list.height
            target: null
            onWheel: event => {
                const delta = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.angleDelta.y / 3
                if (delta === 0)
                    return
                const maximum = Math.max(0, list.contentHeight - list.height)
                list.contentY = Math.max(0, Math.min(maximum, list.contentY - delta))
                event.accepted = true
            }
        }

        ColumnLayout {
            id: entries
            width: list.width - (bar.visible ? bar.contentInset : 0)
            spacing: root.compactPresentation ? 7 : 12

            Text {
                text: root.workbench.lastRunStatus + " · " + root.results.length
                      + (root.translation ? " 条译文" : " 条识别结果")
                color: root.theme.innerMuted
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 13
                wrapMode: Text.Wrap
                Layout.fillWidth: true
                Layout.topMargin: root.compactPresentation ? 0 : 15
            }

            Repeater {
                model: root.results

                ColumnLayout {
                    id: result
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: root.compactPresentation ? 4 : 8

                    Text {
                        text: result.modelData.sourceText
                        textFormat: root.compactPresentation ? Text.PlainText : Text.AutoText
                        color: root.translation ? root.theme.innerMuted : root.theme.innerInk
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: root.compactPresentation ? 14 : root.translation ? 15 : 21
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                    Text {
                        text: root.translation ? result.modelData.translatedText
                              : "置信度 " + Number(result.modelData.confidence).toFixed(2)
                                + " · 位置 (" + result.modelData.left + ", " + result.modelData.top
                                + ") — (" + result.modelData.right + ", " + result.modelData.bottom + ")"
                        textFormat: root.compactPresentation ? Text.PlainText : Text.AutoText
                        color: root.translation ? root.theme.innerInk : root.theme.innerMuted
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: root.compactPresentation ? 18 : root.translation ? 22 : 13
                        font.bold: root.translation
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.theme.innerRule
                    }
                }
            }
        }
    }
}
