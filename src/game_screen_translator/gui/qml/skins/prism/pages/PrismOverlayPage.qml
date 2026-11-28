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
    readonly property var entries: workbench.lastRunOverlayResults
    readonly property bool hasPreview: entries.length > 0 && workbench.lastRunCanvasWidth > 0
                                       && workbench.lastRunCanvasHeight > 0
    readonly property color headingBlue: theme.dark ? "#68adff" : theme.accentText
    signal visualAction(string action)

    component OverlayHeading: ColumnLayout {
        id: heading

        required property string englishTitle
        required property string title
        property string meta: ""
        spacing: 9

        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Text {
                text: heading.englishTitle
                color: root.theme.text
                font.family: root.theme.displayFontFor(text)
                font.pixelSize: 33
                font.bold: true
                font.italic: true
                font.letterSpacing: -1.4
                Layout.alignment: Qt.AlignBaseline
            }

            Text {
                text: heading.title
                color: root.headingBlue
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 17
                font.bold: true
                Layout.minimumWidth: 0
                Layout.alignment: Qt.AlignBaseline
                elide: Text.ElideRight
            }

            Item { Layout.fillWidth: true }

            Text {
                visible: heading.meta.length > 0
                text: heading.meta
                color: root.theme.textSoft
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 13
                Layout.minimumWidth: 0
                Layout.alignment: Qt.AlignBaseline
                elide: Text.ElideRight
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: root.theme.line

            Rectangle {
                anchors.bottom: parent.bottom
                width: 52
                height: 3
                color: root.headingBlue
            }
        }
    }

    Rectangle {
        anchors.fill: parent
        color: root.theme.controlSurface
    }

    PrismPanel {
        objectName: root.theme.active ? "overlayPrimaryPanel" : ""
        anchors.fill: parent
        padding: root.width < 800 ? 12 : 22
        rightPadding: padding - 8
        theme: root.theme
        transitionSerial: root.transitionSerial
        motionEnabled: root.pageMotionEnabled && root.visible

        Flickable {
            id: scroll

            objectName: root.theme.active ? "prismOverlayScroll" : ""
            anchors.fill: parent
            contentWidth: width
            contentHeight: body.implicitHeight + 10
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: Shared.PrismScrollBar { id: scrollBar; theme: root.theme }

            Shared.FocusScrollGuard { flickable: scroll }

            GridLayout {
                id: body

                readonly property bool stacked: width < 650
                readonly property real columnWidth: width - columnSpacing
                width: Math.max(0, scroll.width - scrollBar.contentInset)
                columns: stacked ? 1 : 2
                columnSpacing: Math.max(24, Math.min(52, width * 0.038))
                rowSpacing: 24

                ColumnLayout {
                    objectName: root.theme.active ? "prismOverlayPreviewColumn" : ""
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: body.stacked ? body.width : body.columnWidth * 0.62
                    Layout.alignment: Qt.AlignTop
                    spacing: body.stacked ? 16 : 23

                    OverlayHeading {
                        Layout.fillWidth: true
                        englishTitle: "PREVIEW"
                        title: "字幕预览"
                        meta: root.hasPreview ? "上次译文位置" : ""
                    }

                    PrismOverlayPreview {
                        objectName: root.theme.active ? "overlayLastRunCanvas" : ""
                        theme: root.theme
                        workbench: root.workbench
                        hasRecordedPreview: root.hasPreview
                        canvasWidth: root.workbench.lastRunCanvasWidth
                        canvasHeight: root.workbench.lastRunCanvasHeight
                        entries: root.entries
                        maskOpacity: root.workbench.overlayOpacity
                        Layout.fillWidth: true
                        Layout.preferredHeight: root.hasPreview
                            ? Math.min(width * canvasHeight / Math.max(1, canvasWidth),
                                       Math.max(230, scroll.height - 75))
                            : Math.max(body.stacked ? 230 : 265, Math.min(430, scroll.height * 0.68))
                    }
                }

                ColumnLayout {
                    objectName: root.theme.active ? "prismOverlayStyleColumn" : ""
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: body.stacked ? body.width : body.columnWidth * 0.38
                    Layout.alignment: Qt.AlignTop
                    spacing: 18

                    OverlayHeading {
                        Layout.fillWidth: true
                        englishTitle: "STYLE"
                        title: "字幕样式"
                    }

                    PrismOverlayStyleControls {
                        Layout.fillWidth: true
                        theme: root.theme
                        workbench: root.workbench
                        headingBlue: root.headingBlue
                        onMaskAdjusted: root.visualAction("projection")
                    }
                }
            }
        }
    }
}
