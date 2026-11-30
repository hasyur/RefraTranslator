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
    readonly property bool showExample: viewport.projection.frames.length === 0
    readonly property int historyFontSize: 15
    readonly property int labelPadding: 5
    readonly property int historyGroupCount: viewport.projection.groupCount
    property int requestedHistoryGroup: 0
    readonly property int historyGroup: Math.min(requestedHistoryGroup, historyGroupCount - 1)
    readonly property string placementNote: workbench.lastRunOverlayPlacementNote
    readonly property string sourceLabel: viewport.projection.historical
        ? (workbench.lastRunStatus + " · " + viewport.projection.frames.length + " 处覆盖 · "
           + (placementNote.length > 0 ? "估算屏幕 " : "历史屏幕 ")
           + viewport.projection.screenWidth + " × " + viewport.projection.screenHeight)
        : ((workbench.lastRunAvailable ? workbench.lastRunStatus + " · 未记录可绘制位置" : "尚无上次覆盖结果")
           + " · 所选屏幕 " + viewport.projection.screenWidth + " × " + viewport.projection.screenHeight)

    onHistoryKeyChanged: requestedHistoryGroup = 0
    onHistoryGroupCountChanged:
        requestedHistoryGroup = Math.min(requestedHistoryGroup, historyGroupCount - 1)

    function intersects(a, b) {
        return a.x < b.x + b.width && a.x + a.width > b.x
            && a.y < b.y + b.height && a.y + a.height > b.y
    }

    function fitScreen(availableWidth, availableHeight, screenWidth, screenHeight) {
        const scale = Math.min(availableWidth / screenWidth, availableHeight / screenHeight)
        return Qt.size(Math.max(0, screenWidth * scale), Math.max(0, screenHeight * scale))
    }

    function fitLabel(x, y, width, height, size) {
        return Qt.rect(Math.max(0, Math.min(size.width - width, x)),
                       Math.max(0, Math.min(size.height - height, y)), width, height)
    }

    function freeLabelPosition(width, height, size, occupied) {
        // A free rectangle can slide up until it meets the screen edge or the
        // bottom of an obstacle. Check those rows for the first open span.
        const rows = [0, ...occupied.map(rect => rect.y + rect.height)].sort((a, b) => a - b)
        const leftToRight = occupied.slice().sort((a, b) => a.x - b.x)
        for (const y of rows) {
            if (y + height > size.height)
                break
            let x = 0
            for (const rect of leftToRight) {
                if (x + width <= rect.x)
                    break
                if (y < rect.y + rect.height && y + height > rect.y)
                    x = Math.max(x, rect.x + rect.width)
            }
            if (x + width <= size.width)
                return Qt.rect(x, y, width, height)
        }
        return null
    }

    function calloutPosition(frame, width, height, size, frames, labels) {
        const centerX = frame.x + frame.width / 2
        const centerY = frame.y + frame.height / 2
        const candidates = []
        for (const gap of [6, height + 9, height * 2 + 12, height * 3 + 15]) {
            candidates.push(
                fitLabel(centerX - width / 2, frame.y + frame.height + gap, width, height, size),
                fitLabel(centerX - width / 2, frame.y - height - gap, width, height, size),
                fitLabel(frame.x + frame.width + gap, centerY - height / 2, width, height, size),
                fitLabel(frame.x - width - gap, centerY - height / 2, width, height, size)
            )
        }

        let fallback = null
        for (const candidate of candidates) {
            if (labels.some(label => intersects(label, candidate)))
                continue
            if (!frames.some(other => intersects(other, candidate)))
                return candidate
            fallback = fallback || candidate
        }
        return freeLabelPosition(width, height, size, labels.concat(frames))
            || fallback || freeLabelPosition(width, height, size, labels)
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
                text: record.translatedText.replace(/\s+/g, " ").trim(),
                fullText: record.translatedText
            })
        }

        const groups = []
        const ordered = frames.slice().sort((a, b) => b.width * b.height - a.width * a.height
                                            || a.y - b.y || a.x - b.x || a.text.localeCompare(b.text))
        const height = Math.min(size.height, Math.ceil(historyMetrics.height) + 6)
        for (const frame of ordered) {
            const width = Math.min(size.width, Math.ceil(historyMetrics.advanceWidth(frame.text))
                                                + labelPadding * 2 + 1)
            const inlineSlots = frame.width >= width + 6 && frame.height >= height + 4
                ? [(frame.height - height) / 2, 2, frame.height - height - 2]
                  .map(offset => Qt.rect(frame.x + 3, frame.y + offset, width, height))
                  .filter(candidate => !frames.some(other => other !== frame && intersects(other, candidate)))
                : []
            for (let index = 0; index <= groups.length; ++index) {
                const labels = groups[index] || []
                const inside = inlineSlots.find(candidate => !labels.some(label => intersects(label, candidate)))
                const position = inside || calloutPosition(frame, width, height, size, frames, labels)
                if (!position)
                    continue
                frame.detached = !inside
                frame.label = position
                frame.group = index
                if (index === groups.length)
                    groups.push(labels)
                labels.push(position)
                break
            }
        }
        return frames
    }

    function maskPaths(frames, group) {
        function corners(rect) {
            const right = rect.x + rect.width
            const bottom = rect.y + rect.height
            return [Qt.point(rect.x, rect.y), Qt.point(right, rect.y),
                    Qt.point(right, bottom), Qt.point(rect.x, bottom), Qt.point(rect.x, rect.y)]
        }

        const paths = []
        for (const frame of frames) {
            paths.push(corners(frame))
            if (frame.detached && frame.group === group)
                paths.push(corners(frame.label))
        }
        return paths
    }

    function projectionFor(width, height) {
        const historyWidth = historyScreenWidth
        const historyHeight = historyScreenHeight
        if (historyWidth > 0 && historyHeight > 0) {
            const size = fitScreen(width, height, historyWidth, historyHeight)
            const frames = historyFrames(historyRecords, size)
            if (frames.length > 0)
                return {size: size, frames: frames, screenWidth: historyWidth,
                        screenHeight: historyHeight, historical: true,
                        groupCount: frames.reduce((count, frame) => Math.max(count, frame.group + 1), 1)}
        }
        const screenWidth = Math.max(1, captureScreenWidth)
        const screenHeight = Math.max(1, captureScreenHeight)
        return {size: fitScreen(width, height, screenWidth, screenHeight), frames: [],
                screenWidth: screenWidth, screenHeight: screenHeight, historical: false, groupCount: 1}
    }

    function exampleRect(size) {
        const width = Math.min(Math.max(0, size.width - 12), root.compact ? 265 : 344)
        const height = Math.min(Math.max(0, size.height - 12), root.compact ? 38 : 44)
        if (width < 70 || height < 24)
            return null
        return Qt.rect((size.width - width) / 2, (size.height - height) * 0.85, width, height)
    }

    FontMetrics {
        id: historyMetrics
        font: root.workbench.overlayFontAtSize(root.workbench.overlayFont, root.historyFontSize)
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
                                           ? root.exampleRect(projection.size) : null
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

                    Shape {
                        anchors.fill: parent
                        preferredRendererType: Shape.CurveRenderer
                        ShapePath {
                            fillRule: Qt.WindingFill
                            fillColor: Qt.rgba(0, 0, 0, root.workbench.overlayOpacity)
                            strokeWidth: -1
                            PathMultiline { paths: root.maskPaths(viewport.projection.frames, root.historyGroup) }
                        }
                    }

                    Repeater {
                        model: viewport.projection.frames

                        Item {
                            id: coverage
                            objectName: root.theme.active ? "overlayLastRunEntry" : ""
                            required property var modelData
                            readonly property real maskOpacity: root.workbench.overlayOpacity
                            readonly property bool showLabel: modelData.group === root.historyGroup
                            x: modelData.x
                            y: modelData.y
                            width: modelData.width
                            height: modelData.height

                            Item {
                                parent: maskLayer
                                objectName: root.theme.active ? "overlayHistoryLabelMask" : ""
                                visible: coverage.showLabel && coverage.modelData.detached
                                x: coverage.modelData.label.x
                                y: coverage.modelData.label.y
                                width: coverage.modelData.label.width
                                height: coverage.modelData.label.height
                            }

                            Rectangle {
                                id: leader
                                parent: outlineLayer
                                objectName: root.theme.active ? "overlayHistoryLeader" : ""
                                visible: coverage.showLabel && coverage.modelData.detached && width > 0
                                readonly property rect label: coverage.modelData.label
                                readonly property point labelPoint: Qt.point(
                                    Math.max(label.x, Math.min(label.x + label.width, coverage.x + coverage.width / 2)),
                                    Math.max(label.y, Math.min(label.y + label.height, coverage.y + coverage.height / 2))
                                )
                                readonly property point framePoint: Qt.point(
                                    Math.max(coverage.x, Math.min(coverage.x + coverage.width, labelPoint.x)),
                                    Math.max(coverage.y, Math.min(coverage.y + coverage.height, labelPoint.y))
                                )
                                x: framePoint.x
                                y: framePoint.y
                                width: Math.hypot(labelPoint.x - x, labelPoint.y - y)
                                height: 1
                                rotation: Math.atan2(labelPoint.y - y, labelPoint.x - x) * 180 / Math.PI
                                transformOrigin: Item.Left
                                color: Qt.alpha(root.theme.innerPink, 0.88)
                            }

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
                                id: historySubtitle
                                objectName: root.theme.active ? "overlayHistorySubtitle" : ""
                                parent: subtitleLayer
                                visible: coverage.showLabel
                                x: coverage.modelData.label.x + root.labelPadding
                                y: coverage.modelData.label.y
                                width: Math.max(0, coverage.modelData.label.width - root.labelPadding * 2)
                                height: coverage.modelData.label.height
                                clip: true
                                maximumLineCount: 1
                                workbench: root.workbench
                                text: coverage.modelData.text
                                subtitlePixelSize: root.historyFontSize
                                activeFocusOnTab: visible
                                Accessible.role: Accessible.Button
                                Accessible.name: coverage.modelData.fullText
                                Accessible.description: "查看完整译文"

                                function showFullText() {
                                    translationDialog.translation = coverage.modelData.fullText
                                    Qt.callLater(translationDialog.open)
                                }

                                Keys.onReturnPressed: showFullText()
                                Keys.onEnterPressed: showFullText()
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: historySubtitle.showFullText()
                                }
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

            RowLayout {
                visible: root.historyGroupCount > 1
                Layout.alignment: Qt.AlignTop
                spacing: 8

                DohnaOutputAction {
                    objectName: root.theme.active ? "overlayHistoryPreviousGroup" : ""
                    theme: root.theme
                    text: "上一组"
                    implicitHeight: 22
                    enabled: root.historyGroup > 0
                    onClicked: root.requestedHistoryGroup = root.historyGroup - 1
                }
                Text {
                    objectName: root.theme.active ? "overlayHistoryGroupNumber" : ""
                    text: (root.historyGroup + 1) + " / " + root.historyGroupCount
                    color: root.theme.innerMuted
                    font.family: root.theme.monoFontFor(text)
                    font.pixelSize: 13
                    Accessible.name: "译文组 " + text
                }
                DohnaOutputAction {
                    objectName: root.theme.active ? "overlayHistoryNextGroup" : ""
                    theme: root.theme
                    text: "下一组"
                    implicitHeight: 22
                    enabled: root.historyGroup + 1 < root.historyGroupCount
                    onClicked: root.requestedHistoryGroup = root.historyGroup + 1
                }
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

    PrismDialog {
        id: translationDialog
        objectName: root.theme.active ? "overlayHistoryTranslationDialog" : ""
        surfaceName: "overlayHistoryTranslationDialog"
        property string translation: ""
        parent: Overlay.overlay
        anchors.centerIn: parent
        theme: root.theme
        title: "上次覆盖译文"
        acceptText: "关闭"
        showRejectButton: false
        width: Math.min(560, root.width - 40)

        Flickable {
            id: fullTextScroll
            Layout.fillWidth: true
            Layout.preferredHeight: 190
            clip: true
            contentWidth: width
            contentHeight: fullText.contentHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { }

            TextEdit {
                id: fullText
                objectName: root.theme.active ? "overlayHistoryFullTranslation" : ""
                Accessible.name: "完整译文"
                width: fullTextScroll.width - 12
                height: contentHeight
                text: translationDialog.translation
                color: root.theme.innerInk
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 16
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.Wrap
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
