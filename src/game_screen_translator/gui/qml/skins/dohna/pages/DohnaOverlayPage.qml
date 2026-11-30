pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs as Dialogs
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
    signal visualAction(string action)

    property int previewIndex: 0
    readonly property bool compact: width < 750 || height < 570
    readonly property bool hasCanvas: workbench.lastRunAvailable
                                      && workbench.lastRunCanvasWidth > 0
                                      && workbench.lastRunCanvasHeight > 0

    Flickable {
        id: scroll
        objectName: root.theme.active ? "overlayPageScroll" : ""
        anchors.fill: parent
        anchors.rightMargin: -bar.contentInset
        clip: true
        contentWidth: width
        contentHeight: page.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: Shared.PrismScrollBar { id: bar; theme: root.theme }
        Shared.FocusScrollGuard { flickable: scroll }

        ColumnLayout {
            id: page
            objectName: root.theme.active ? "overlayPrimaryPanel" : ""
            width: scroll.width - bar.contentInset
            spacing: 0

            DohnaOutputTabs {
                theme: root.theme
                compact: root.compact
                titles: ["样式预览", "上次覆盖位置"]
                tabNames: ["overlayStylePreviewTab", "overlayLastRunTab"]
                currentIndex: root.previewIndex
                Layout.fillWidth: true
                onTabRequested: index => { root.previewIndex = index }
            }

            StackLayout {
                currentIndex: root.previewIndex
                Layout.fillWidth: true
                Layout.minimumHeight: root.compact ? 210 : 247
                Layout.preferredHeight: Layout.minimumHeight
                Layout.topMargin: root.compact ? 18 : 28

                Rectangle {
                    id: landscape
                    objectName: root.theme.active ? "overlayStyleLandscape" : ""
                    color: "#aac2c7"
                    clip: true

                    function pathFor(points) {
                        return points.map(point => Qt.point(width * point[0], height * point[1]))
                    }

                    Rectangle {
                        x: landscape.width * 0.746
                        y: landscape.height * 0.075
                        width: 60
                        height: 60
                        radius: 30
                        color: "#eee7c7"
                    }

                    Shape {
                        anchors.fill: parent
                        preferredRendererType: Shape.CurveRenderer

                        ShapePath {
                            strokeWidth: -1
                            fillColor: "#789599"
                            PathPolyline {
                                path: landscape.pathFor([
                                    [0, 0.71], [0.135, 0.44], [0.21, 0.57], [0.40, 0.23],
                                    [0.59, 0.58], [0.77, 0.30], [1, 0.60], [1, 1], [0, 1], [0, 0.71]
                                ])
                            }
                        }
                        ShapePath {
                            strokeWidth: -1
                            fillColor: "#45636a"
                            PathPolyline {
                                path: landscape.pathFor([
                                    [0, 0.67], [0.16, 0.79], [0.37, 0.49], [0.52, 0.67],
                                    [0.67, 0.46], [0.83, 0.74], [1, 0.51], [1, 1], [0, 1], [0, 0.67]
                                ])
                            }
                        }
                        ShapePath {
                            strokeWidth: -1
                            fillColor: "#2c454c"
                            PathPolyline {
                                path: landscape.pathFor([
                                    [0, 0.90], [0.18, 0.77], [0.40, 0.85], [0.57, 0.71],
                                    [0.80, 0.82], [1, 0.64], [1, 1], [0, 1], [0, 0.90]
                                ])
                            }
                        }
                    }

                    Rectangle {
                        objectName: root.theme.active ? "overlaySampleMask" : ""
                        readonly property real maskOpacity: root.workbench.overlayOpacity
                        anchors.horizontalCenter: parent.horizontalCenter
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: parent.height * (root.compact ? 0.14 : 0.19)
                        width: Math.min(parent.width - 32, root.compact ? 265 : 344)
                        height: root.compact ? 43 : 51
                        color: Qt.rgba(0, 0, 0, maskOpacity)

                        Shared.OverlaySubtitle {
                            objectName: root.theme.active ? "overlaySampleSubtitle" : ""
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            horizontalAlignment: Text.AlignHCenter
                            workbench: root.workbench
                            text: "继续游戏　Continue"
                            subtitlePixelSize: root.compact ? 21 : 23
                        }
                    }
                }

                Rectangle {
                    color: "#eee9e6"

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 6

                        Item {
                            id: lastRunCanvas
                            objectName: root.theme.active ? "overlayLastRunCanvas" : ""
                            visible: root.hasCanvas
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            Rectangle {
                                id: scene
                                objectName: root.theme.active ? "overlayCanvas" : ""
                                readonly property real canvasWidth: Math.max(1, root.workbench.lastRunCanvasWidth)
                                readonly property real canvasHeight: Math.max(1, root.workbench.lastRunCanvasHeight)
                                readonly property real fitScale: Math.min(
                                    lastRunCanvas.width / canvasWidth, lastRunCanvas.height / canvasHeight
                                )
                                anchors.centerIn: parent
                                width: Math.max(1, canvasWidth * fitScale)
                                height: Math.max(1, canvasHeight * fitScale)
                                color: root.theme.previewSurface
                                border.color: "#aaa0a7"
                                clip: true

                                Repeater {
                                    model: root.workbench.lastRunOverlayResults

                                    Rectangle {
                                        objectName: root.theme.active ? "overlayLastRunEntry" : ""
                                        required property var modelData
                                        readonly property real maskOpacity: root.workbench.overlayOpacity
                                        x: modelData.left * scene.fitScale
                                        y: modelData.top * scene.fitScale
                                        width: Math.max(2, (modelData.right - modelData.left) * scene.fitScale)
                                        height: Math.max(2, (modelData.bottom - modelData.top) * scene.fitScale)
                                        color: Qt.rgba(0, 0, 0, maskOpacity)
                                        border.color: "#ab697f"
                                        clip: true

                                        Shared.OverlaySubtitle {
                                            anchors.fill: parent
                                            anchors.margins: 3
                                            workbench: root.workbench
                                            text: parent.modelData.translatedText
                                            subtitlePixelSize: Math.max(9, Math.min(16, parent.height * 0.42))
                                        }
                                    }
                                }
                            }
                        }

                        Text {
                            objectName: root.theme.active ? "overlayLastRunUnavailable" : ""
                            visible: !root.hasCanvas
                            text: root.workbench.lastRunAvailable
                                  ? "上次运行未记录可显示的覆盖位置"
                                  : "尚无上次覆盖结果"
                            color: "#211b27"
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 20
                            font.bold: true
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignBottom
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80
                        }

                        Text {
                            text: root.hasCanvas && root.workbench.lastRunOverlayResults.length > 0
                                  ? root.workbench.overlayStatus
                                  : root.workbench.lastRunStatus + "\n" + root.workbench.overlayStatus
                            color: "#655e69"
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 14
                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignTop
                            Layout.fillWidth: true
                            Layout.fillHeight: !root.hasCanvas
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: root.compact ? 17 : 23

                Text {
                    text: "黑色遮罩"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: root.compact ? 17 : 20
                    font.bold: true
                    color: "#211b27"
                    Layout.fillWidth: true
                }

                Text {
                    objectName: root.theme.active ? "overlayOpacityValue" : ""
                    text: Math.round(root.workbench.overlayOpacity * 100) + "%"
                    font.family: root.theme.monoFontFor(text)
                    font.pixelSize: 26
                    font.bold: true
                    color: "#211b27"
                }
            }

            Slider {
                id: opacitySlider
                objectName: root.theme.active ? "overlayProjectionAction" : ""
                Accessible.name: "黑色遮罩强度"
                property bool changedDuringGesture: false
                from: 0
                to: 1
                stepSize: 0.01
                snapMode: Slider.SnapAlways
                value: root.workbench.overlayOpacity
                enabled: root.workbench.hasProfile
                padding: 0
                implicitHeight: 36
                Layout.fillWidth: true
                Layout.bottomMargin: root.compact ? 9 : 21

                background: Rectangle {
                    y: (opacitySlider.height - height) / 2
                    width: opacitySlider.width
                    height: root.compact ? 7 : 5
                    radius: 2
                    color: "#c6bfc3"
                    Rectangle {
                        width: opacitySlider.width * opacitySlider.visualPosition
                        height: parent.height
                        radius: parent.radius
                        color: "#211b27"
                    }
                }

                handle: Rectangle {
                    x: opacitySlider.visualPosition * (opacitySlider.availableWidth - width)
                    y: (opacitySlider.height - height) / 2
                    implicitWidth: root.compact ? 15 : 21
                    implicitHeight: implicitWidth
                    radius: width / 2
                    color: root.compact && !opacitySlider.activeFocus && !opacitySlider.pressed
                           ? "#211b27" : "#ff2589"
                    border.width: width > 15 ? 2 : 1
                    border.color: "#211b27"
                }

                onMoved: {
                    root.workbench.setOverlayOpacity(value)
                    if (pressed)
                        changedDuringGesture = true
                }
                onPressedChanged: {
                    if (pressed) {
                        changedDuringGesture = false
                    } else if (changedDuringGesture) {
                        changedDuringGesture = false
                        root.visualAction("projection")
                    }
                }

                Shared.SettingHint {
                    theme: root.theme
                    target: opacitySlider
                    description: "0% 仅模糊，1–100% 叠加对应强度的黑色遮罩。应用更改后写入运行配置。"
                    settingKey: "overlay-opacity"
                }
            }

            Rectangle { color: "#ccc4c4"; Layout.fillWidth: true; Layout.preferredHeight: 1 }

            RowLayout {
                Layout.fillWidth: true
                Layout.preferredHeight: root.compact ? 56 : 78
                spacing: 14

                Text {
                    text: "字幕字体"
                    color: "#211b27"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: root.compact ? 16 : 20
                    font.bold: true
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                }
                Text {
                    objectName: root.theme.active ? "overlayFontLabel" : ""
                    text: root.workbench.overlayFontLabel
                    color: "#655e69"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 16
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    ToolTip.visible: fontHover.hovered && root.workbench.overlayFontPath.length > 0
                    ToolTip.text: text + "\n" + root.workbench.overlayFontPath
                    ToolTip.delay: 500
                    HoverHandler { id: fontHover }
                }
                DohnaOutputAction {
                    objectName: root.theme.active ? "overlayResetFont" : ""
                    theme: root.theme
                    text: "恢复默认字体"
                    visible: root.workbench.overlayFontPath.length > 0
                    enabled: root.workbench.hasProfile
                    onClicked: root.workbench.resetOverlayFont()
                }
                DohnaOutputAction {
                    objectName: root.theme.active ? "overlaySelectFont" : ""
                    theme: root.theme
                    text: "选择字体…"
                    enabled: root.workbench.hasProfile
                    onClicked: fontDialog.open()
                }
            }

            Rectangle { color: "#ccc4c4"; Layout.fillWidth: true; Layout.preferredHeight: 1 }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: root.compact ? 9 : 22
                objectName: root.theme.active ? "overlaySecondaryPanel" : ""

                DohnaOutputAction {
                    objectName: root.theme.active ? "overlayPickTextColor" : ""
                    theme: root.theme
                    text: "文字颜色"
                    labelColor: "#211b27"
                    showSwatch: true
                    swatch: root.workbench.overlayTextColor
                    enabled: root.workbench.hasProfile
                    onClicked: {
                        textColorDialog.selectedColor = swatch
                        textColorDialog.open()
                    }
                }
                Item { Layout.fillWidth: true }
                DohnaOutputAction {
                    objectName: root.theme.active ? "overlayPickOutlineColor" : ""
                    theme: root.theme
                    text: "描边颜色"
                    labelColor: "#211b27"
                    showSwatch: true
                    swatch: root.workbench.overlayOutlineColor
                    enabled: root.workbench.hasProfile
                    onClicked: {
                        outlineColorDialog.selectedColor = swatch
                        outlineColorDialog.open()
                    }
                }
                Item { Layout.fillWidth: true }
                DohnaOutputSwitch {
                    objectName: root.theme.active ? "overlayOutlineToggle" : ""
                    theme: root.theme
                    text: "启用描边"
                    checked: root.workbench.overlayOutlineEnabled
                    enabled: root.workbench.hasProfile
                    onToggled: root.workbench.setOverlayOutlineEnabled(checked)
                }
            }
        }
    }

    Dialogs.FileDialog {
        id: fontDialog
        objectName: root.theme.active ? "overlayFontDialog" : ""
        title: "选择译文字体"
        nameFilters: ["字体文件 (*.ttf *.otf *.TTF *.OTF)"]
        onAccepted: root.workbench.setOverlayFontFile(selectedFile)
    }

    Dialogs.ColorDialog {
        id: textColorDialog
        objectName: root.theme.active ? "overlayTextColorDialog" : ""
        title: "选择译文字色"
        options: Dialogs.ColorDialog.ShowAlphaChannel
        onAccepted: root.workbench.setOverlayTextColor(selectedColor)
    }

    Dialogs.ColorDialog {
        id: outlineColorDialog
        objectName: root.theme.active ? "overlayOutlineColorDialog" : ""
        title: "选择描边颜色"
        options: Dialogs.ColorDialog.ShowAlphaChannel
        onAccepted: root.workbench.setOverlayOutlineColor(selectedColor)
    }
}
