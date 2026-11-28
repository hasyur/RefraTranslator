pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes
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
    readonly property int percentage: Math.round(workbench.overlayOpacity * 100)
    readonly property bool compact: height < 530
    signal visualAction(string action)

    component SubtitleDetail: PrismOverlaySurface {
        required property real maskOpacity
        dark: root.theme.dark
        clip: true

        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width * 0.88, subtitle.implicitWidth + 24)
            height: Math.min(parent.height, subtitle.implicitHeight + 14)
            color: Qt.rgba(0, 0, 0, parent.maskOpacity)

            Shared.OverlaySubtitle {
                id: subtitle
                anchors.centerIn: parent
                width: Math.max(0, parent.width - 24)
                workbench: root.workbench
                text: root.hasPreview ? root.entries[0].translatedText : ""
                subtitlePixelSize: root.compact ? 19 : 24
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }

    Rectangle {
        anchors.fill: parent
        color: root.theme.workspaceSurface
    }

    PrismPanel {
        objectName: root.theme.active ? "overlayPrimaryPanel" : ""
        anchors.fill: parent
        theme: root.theme
        padding: 12
        transitionSerial: root.transitionSerial
        motionEnabled: root.pageMotionEnabled && root.visible

        ColumnLayout {
            id: body
            anchors.fill: parent
            spacing: root.compact ? 10 : 16

            SectionHeader {
                theme: root.theme
                englishTitle: "PREVIEW"
                title: "覆盖效果"
                meta: root.hasPreview ? "上次译文位置" : ""
                Layout.fillWidth: true
            }

            Item {
                id: stage
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                ColumnLayout {
                    anchors.centerIn: parent
                    width: Math.min(parent.width, 440)
                    spacing: 8
                    visible: !root.hasPreview

                    Shared.ReadingEmptyState {
                        objectName: root.theme.active ? "overlayLastRunUnavailable" : ""
                        Layout.fillWidth: true
                        Layout.preferredHeight: showArtwork ? 152 : 84
                        showArtwork: stage.height >= 225
                        theme: root.theme
                        title: "暂无字幕预览"
                        detail: root.workbench.lastRunAvailable
                                ? "上次运行没有可定位的译文"
                                : "完成一次翻译后，这里会显示字幕的位置和遮罩效果"
                    }

                    Shared.OverlayStyleSample {
                        Layout.fillWidth: true
                        theme: root.theme
                        workbench: root.workbench
                    }
                }

                RowLayout {
                    visible: root.hasPreview
                    anchors.fill: parent
                    spacing: root.compact ? 14 : 20

                    PrismOverlayPreview {
                        objectName: root.theme.active ? "overlayLastRunCanvas" : ""
                        theme: root.theme
                        workbench: root.workbench
                        Layout.preferredWidth: stage.width * 0.65
                        Layout.fillHeight: true
                        Layout.alignment: Qt.AlignTop
                        canvasWidth: root.workbench.lastRunCanvasWidth
                        canvasHeight: root.workbench.lastRunCanvasHeight
                        entries: root.entries
                        maskOpacity: root.workbench.overlayOpacity
                    }

                    Rectangle {
                        color: root.theme.line
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                    }

                    PrismPanel {
                        objectName: root.theme.active ? "overlaySecondaryPanel" : ""
                        theme: root.theme
                        padding: 0
                        motionRole: "secondary"
                        transitionSerial: root.transitionSerial
                        motionEnabled: root.pageMotionEnabled && root.visible
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumWidth: 200

                        ColumnLayout {
                            id: comparison
                            anchors.fill: parent
                            spacing: root.compact ? 5 : 8
                            readonly property real cropHeight: Math.max(0, (height - (root.compact ? 71 : 93)) / 2)

                            Text {
                                text: "字幕局部"
                                color: root.theme.text
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 18
                                font.weight: Font.DemiBold
                            }

                            Text {
                                text: "无遮罩 · 0%"
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                Layout.topMargin: root.compact ? 3 : 6
                            }

                            SubtitleDetail {
                                objectName: root.theme.active ? "prismOverlayUnmasked" : ""
                                maskOpacity: 0
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.min(root.compact ? 50 : 66, comparison.cropHeight)
                            }

                            Text {
                                text: "当前遮罩 · " + root.percentage + "%"
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                Layout.topMargin: root.compact ? 3 : 8
                            }

                            SubtitleDetail {
                                objectName: root.theme.active ? "prismOverlayCurrent" : ""
                                maskOpacity: root.workbench.overlayOpacity
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.min(root.compact ? 50 : 66, comparison.cropHeight)
                            }

                            Item { Layout.fillHeight: true }
                        }
                    }
                }
            }

            Shared.OverlayStyleControls {
                Layout.fillWidth: true
                theme: root.theme
                workbench: root.workbench
            }

            Rectangle {
                color: root.theme.line
                Layout.fillWidth: true
                Layout.preferredHeight: 1
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: root.compact ? 68 : 88
                spacing: root.compact ? 16 : 24

                ColumnLayout {
                    Layout.preferredWidth: body.width * 0.23
                    spacing: 9

                    Text {
                        id: strengthLabel
                        text: "黑色遮罩强度"
                        color: root.theme.text
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 18
                        font.weight: Font.DemiBold

                        Shared.SettingHint {
                            theme: root.theme
                            target: strengthLabel
                            settingPart: "label"
                            settingKey: strength.settingKey
                            description: strength.settingDescription
                        }
                    }

                    Text {
                        text: "点「应用更改」保存"
                        color: root.theme.textSoft
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0

                    PrismSlider {
                        id: strength
                        objectName: root.theme.active ? "overlayProjectionAction" : ""
                        property bool changedDuringGesture: false
                        theme: root.theme
                        accessibleName: "黑色遮罩强度"
                        settingDescription: "0% 仅模糊。提高强度会加深字幕背景。"
                        settingKey: "overlay-opacity"
                        from: 0
                        to: 1
                        value: root.workbench.overlayOpacity
                        stepSize: 0.01
                        leftPadding: 9
                        rightPadding: 9
                        Layout.fillWidth: true
                        onMoved: {
                            root.workbench.setOverlayOpacity(value)
                            if (pressed)
                                changedDuringGesture = true
                            else
                                root.visualAction("projection")
                        }
                        onPressedChanged: {
                            if (!pressed && changedDuringGesture) {
                                changedDuringGesture = false
                                root.visualAction("projection")
                            }
                        }

                        background: Rectangle {
                            x: strength.leftPadding + strength.handle.width / 2
                            y: (strength.height - height) / 2
                            width: Math.max(0, strength.availableWidth - strength.handle.width)
                            height: strength.activeFocus ? 4 : 3
                            color: root.theme.lineStrong

                            Rectangle {
                                width: parent.width * strength.visualPosition
                                height: parent.height
                                color: root.theme.accent
                            }
                        }

                        handle: Shape {
                            x: strength.leftPadding
                               + strength.visualPosition * (strength.availableWidth - width)
                            y: (strength.height - height) / 2
                            width: 18
                            height: 20
                            ShapePath {
                                strokeWidth: strength.activeFocus ? 1 : -1
                                strokeColor: root.theme.text
                                fillColor: root.theme.accent
                                startX: 6
                                startY: 0
                                PathLine { x: 18; y: 0 }
                                PathLine { x: 12; y: 20 }
                                PathLine { x: 0; y: 20 }
                                PathLine { x: 6; y: 0 }
                            }
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 19

                        Repeater {
                            model: [0, 50, 100]

                            Text {
                                required property int modelData
                                x: strength.leftPadding + strength.handle.width / 2
                                   + modelData / 100 * (strength.availableWidth - strength.handle.width)
                                   - width / 2
                                text: modelData + "%"
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 12
                            }
                        }
                    }
                }

                Text {
                    objectName: root.theme.active ? "overlayOpacityValue" : ""
                    Layout.preferredWidth: root.compact ? 76 : 100
                    Layout.alignment: Qt.AlignVCenter
                    horizontalAlignment: Text.AlignRight
                    text: root.percentage + "%"
                    color: root.theme.accentText
                    font.family: root.theme.displayFontFor(text)
                    font.pixelSize: root.compact ? 34 : 42
                    font.weight: Font.Bold
                    font.italic: true
                }
            }
        }
    }
}
