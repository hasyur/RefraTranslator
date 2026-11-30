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

    readonly property bool compact: width < 750 || height < 570
    // The controller also notifies for style edits. Keep the coverage delegates
    // alive while the user drags the mask slider or picks colors.
    readonly property string historyKey: JSON.stringify(workbench.lastRunOverlayScreenResults)
    readonly property var historyRecords: JSON.parse(historyKey)
    readonly property int historyScreenWidth: workbench.lastRunOverlayScreenWidth
    readonly property int historyScreenHeight: workbench.lastRunOverlayScreenHeight
    readonly property int captureScreenWidth: workbench.captureDisplayWidth
    readonly property int captureScreenHeight: workbench.captureDisplayHeight
    readonly property bool showExample: !viewport.projection.frames.some(frame => frame.showText)
    readonly property string placementNote: workbench.lastRunOverlayPlacementNote
    readonly property string sourceLabel: viewport.projection.historical
        ? (workbench.lastRunStatus + " · " + viewport.projection.frames.length + " 处覆盖 · "
           + (placementNote.length > 0 ? "估算屏幕 " : "历史屏幕 ")
           + viewport.projection.screenWidth + " × " + viewport.projection.screenHeight)
        : ((workbench.lastRunAvailable ? workbench.lastRunStatus + " · 未记录可绘制位置" : "尚无上次覆盖结果")
           + " · 所选屏幕 " + viewport.projection.screenWidth + " × " + viewport.projection.screenHeight)

    function intersects(a, b) {
        return a.x < b.x + b.width && a.x + a.width > b.x
            && a.y < b.y + b.height && a.y + a.height > b.y
    }

    function fitScreen(availableWidth, availableHeight, screenWidth, screenHeight) {
        const scale = Math.min(availableWidth / screenWidth, availableHeight / screenHeight)
        return Qt.size(Math.max(0, screenWidth * scale), Math.max(0, screenHeight * scale))
    }

    function historyFrames(records, size) {
        if (size.width < 1 || size.height < 1)
            return []

        const frames = []
        for (const record of records) {
            const left = Math.max(0, record.left) * size.width
            const top = Math.max(0, record.top) * size.height
            const right = Math.min(1, record.right) * size.width
            const bottom = Math.min(1, record.bottom) * size.height
            if (!(right > left && bottom > top))
                continue

            // Center a one-pixel mark over any sub-pixel box, staying within the screen.
            const width = Math.max(1, right - left)
            const height = Math.max(1, bottom - top)
            frames.push({
                x: Math.max(0, Math.min(size.width - width, (left + right - width) / 2)),
                y: Math.max(0, Math.min(size.height - height, (top + bottom - height) / 2)),
                width: width,
                height: height,
                text: record.translatedText,
                showText: false
            })
        }

        // Keep every real outline. Prefer the larger rectangle when two labels could overlap.
        const labels = []
        for (const frame of frames.slice().sort((a, b) => b.width * b.height - a.width * a.height)) {
            if (frame.text && frame.width >= 46 && frame.height >= 17
                    && !labels.some(label => root.intersects(label, frame))) {
                frame.showText = true
                labels.push(frame)
            }
        }
        return frames
    }

    function projectionFor(width, height) {
        const historyWidth = historyScreenWidth
        const historyHeight = historyScreenHeight
        if (historyWidth > 0 && historyHeight > 0) {
            const size = fitScreen(width, height, historyWidth, historyHeight)
            const frames = historyFrames(historyRecords, size)
            if (frames.length > 0)
                return {size: size, frames: frames, screenWidth: historyWidth,
                        screenHeight: historyHeight, historical: true}
        }
        const screenWidth = Math.max(1, captureScreenWidth)
        const screenHeight = Math.max(1, captureScreenHeight)
        return {size: fitScreen(width, height, screenWidth, screenHeight), frames: [],
                screenWidth: screenWidth, screenHeight: screenHeight, historical: false}
    }

    function exampleRect(size, frames) {
        const width = Math.min(Math.max(0, size.width - 12), root.compact ? 265 : 344)
        const height = Math.min(Math.max(0, size.height - 12), root.compact ? 38 : 44)
        if (width < 70 || height < 24)
            return null
        for (const vertical of [0.85, 0.15, 0.5, 0.3, 0.7]) {
            for (const horizontal of [0.5, 0.1, 0.9]) {
                const candidate = Qt.rect((size.width - width) * horizontal,
                                          (size.height - height) * vertical, width, height)
                if (!frames.some(frame => root.intersects(frame, candidate)))
                    return candidate
            }
        }
        return null
    }

    ColumnLayout {
        id: page
        objectName: root.theme.active ? "overlayPrimaryPanel" : ""
        anchors.fill: parent
        spacing: 0

        Text {
            text: "字幕预览"
            color: root.theme.innerInk
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: root.compact ? 26 : 32
            font.weight: Font.Black
            Layout.fillWidth: true
            Layout.bottomMargin: root.compact ? 8 : 12
        }

        Item {
            id: viewport
            objectName: root.theme.active ? "overlayLastRunCanvas" : ""
            readonly property var projection: root.projectionFor(width, height)
            readonly property var example: root.showExample
                                           ? root.exampleRect(projection.size, projection.frames) : null
            Layout.fillWidth: true
            Layout.fillHeight: true

            Rectangle {
                id: landscape
                objectName: root.theme.active ? "overlayCanvas" : ""
                anchors.centerIn: parent
                width: viewport.projection.size.width
                height: viewport.projection.size.height
                color: "#aac2c7"
                clip: true

                function pathFor(points) {
                    return points.map(point => Qt.point(width * point[0], height * point[1]))
                }

                Rectangle {
                    x: landscape.width * 0.746
                    y: landscape.height * 0.075
                    width: Math.min(60, landscape.width * 0.14, landscape.height * 0.24)
                    height: width
                    radius: width / 2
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

                // Masks, outlines and glyphs paint in separate passes so snapshot
                // order cannot hide an outline or place it on top of readable text.
                Item {
                    id: maskLayer
                    anchors.fill: parent
                    z: 1

                    Repeater {
                        model: viewport.projection.frames

                        Rectangle {
                            id: coverage
                            objectName: root.theme.active ? "overlayLastRunEntry" : ""
                            required property var modelData
                            readonly property real maskOpacity: root.workbench.overlayOpacity
                            x: modelData.x
                            y: modelData.y
                            width: modelData.width
                            height: modelData.height
                            color: modelData.showText ? Qt.rgba(0, 0, 0, maskOpacity) : "transparent"

                            Rectangle {
                                parent: outlineLayer
                                x: coverage.x
                                y: coverage.y
                                width: coverage.width
                                height: coverage.height
                                color: "transparent"
                                border.color: Qt.alpha(root.theme.innerPink, 0.88)
                            }

                            Shared.OverlaySubtitle {
                                objectName: root.theme.active ? "overlayHistorySubtitle" : ""
                                parent: subtitleLayer
                                x: coverage.x + 3
                                y: coverage.y
                                width: Math.max(0, coverage.width - 6)
                                height: coverage.height
                                clip: true
                                visible: coverage.modelData.showText
                                workbench: root.workbench
                                text: coverage.modelData.text
                                subtitlePixelSize: Math.max(11, Math.min(20, Math.floor(height * 0.48)))
                            }
                        }
                    }
                }

                Item { id: outlineLayer; anchors.fill: parent; z: 2 }
                Item { id: subtitleLayer; anchors.fill: parent; z: 3 }
                Item { id: exampleLayer; anchors.fill: parent; z: 4 }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 7
            spacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2

                Text {
                    objectName: root.theme.active ? "overlayPreviewSource" : ""
                    text: root.sourceLabel + (root.showExample ? " · 样式示例" : "")
                    color: root.theme.innerMuted
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                }

                Text {
                    objectName: root.theme.active ? "overlayPreviewPlacementNote" : ""
                    visible: root.placementNote.length > 0
                    text: root.placementNote
                    color: root.theme.innerMuted
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                }
            }

            Text {
                text: (root.workbench.overlayOpacity === 0 ? "仅模糊 · " : "") + "OBS 译文源："
                      + (root.workbench.browserOverlayEnabled ? "开启" : "关闭")
                color: root.theme.innerMuted
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
                Layout.alignment: Qt.AlignTop
            }

            Item {
                id: exampleSlot
                visible: root.showExample && viewport.example === null
                Layout.preferredWidth: 168
                Layout.preferredHeight: 32
            }
        }

        Rectangle {
            id: example
            objectName: root.theme.active ? "overlaySampleMask" : ""
            readonly property real maskOpacity: root.workbench.overlayOpacity
            readonly property int nominalSize: root.compact ? 20 : 22
            readonly property bool onLandscape: viewport.example !== null
            parent: onLandscape ? exampleLayer : exampleSlot
            visible: root.showExample
            x: onLandscape ? viewport.example.x : 0
            y: onLandscape ? viewport.example.y : 0
            width: onLandscape ? viewport.example.width : exampleSlot.width
            height: onLandscape ? viewport.example.height : exampleSlot.height
            color: Qt.rgba(0, 0, 0, maskOpacity)
            clip: true

            TextMetrics {
                id: exampleMetrics
                text: exampleSubtitle.text
                font: root.workbench.overlayFontAtSize(root.workbench.overlayFont, example.nominalSize)
            }

            Shared.OverlaySubtitle {
                id: exampleSubtitle
                objectName: root.theme.active ? "overlaySampleSubtitle" : ""
                anchors.fill: parent
                anchors.leftMargin: 6
                anchors.rightMargin: 6
                horizontalAlignment: Text.AlignHCenter
                workbench: root.workbench
                text: "继续游戏　Continue"
                subtitlePixelSize: Math.max(11, Math.min(example.nominalSize,
                    Math.floor(example.nominalSize * width / Math.max(1, exampleMetrics.advanceWidth))))
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: root.compact ? 8 : 12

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
            implicitHeight: 29
            Layout.fillWidth: true
            Layout.bottomMargin: root.compact ? 4 : 8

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
            Layout.preferredHeight: root.compact ? 42 : 49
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
            Layout.topMargin: root.compact ? 4 : 8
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
