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
    property bool exampleRequested: false
    readonly property bool usingLastRun: workbench.lastRunAvailable && !exampleRequested
    readonly property int percentage: Math.round(workbench.overlayOpacity * 100)
    readonly property bool compact: height < 530
    readonly property var example: [{
        left: 353, top: 247, right: 519, bottom: 289, translatedText: "打开旅行记录"
    }]
    signal visualAction(string action)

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

            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                SectionHeader {
                    theme: root.theme
                    englishTitle: "PREVIEW"
                    title: "覆盖效果"
                    meta: root.usingLastRun ? "示例场景 · 上次译文位置" : "示例场景"
                    Layout.fillWidth: true
                }

                PrismButton {
                    objectName: root.theme.active ? "prismOverlayPreviewMode" : ""
                    theme: root.theme
                    visible: root.workbench.lastRunAvailable
                    quiet: true
                    text: root.usingLastRun ? "查看示例字幕" : "查看上次译文"
                    onClicked: root.exampleRequested = !root.exampleRequested
                }
            }

            Item {
                id: stage
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                RowLayout {
                    anchors.fill: parent
                    spacing: root.compact ? 14 : 20

                    PrismOverlayPreview {
                        objectName: root.theme.active ? "overlayLastRunCanvas" : ""
                        theme: root.theme
                        Layout.preferredWidth: stage.width * 0.65
                        Layout.fillHeight: true
                        Layout.alignment: Qt.AlignTop
                        lastRun: root.usingLastRun
                        canvasWidth: lastRun ? Math.max(1, root.workbench.lastRunCanvasWidth) : 640
                        canvasHeight: lastRun ? Math.max(1, root.workbench.lastRunCanvasHeight) : 360
                        entries: lastRun ? root.workbench.lastRunOverlayResults : root.example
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
                                text: "仅模糊 · 0%"
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                Layout.topMargin: root.compact ? 3 : 6
                            }

                            PrismOverlayPreview {
                                objectName: root.theme.active ? "prismOverlayBlurOnly" : ""
                                theme: root.theme
                                detail: true
                                entries: root.example
                                maskOpacity: 0
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.min(width * 76 / 200, comparison.cropHeight)
                            }

                            Text {
                                text: "当前效果 · " + root.percentage + "%"
                                color: root.theme.textSoft
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                Layout.topMargin: root.compact ? 3 : 8
                            }

                            PrismOverlayPreview {
                                objectName: root.theme.active ? "prismOverlayCurrent" : ""
                                theme: root.theme
                                detail: true
                                entries: root.example
                                maskOpacity: root.workbench.overlayOpacity
                                Layout.fillWidth: true
                                Layout.preferredHeight: Math.min(width * 76 / 200, comparison.cropHeight)
                            }

                            Item { Layout.fillHeight: true }
                        }
                    }
                }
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
