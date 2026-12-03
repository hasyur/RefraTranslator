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
    property bool workbenchDialogVisible: false
    signal visualAction(string action)

    readonly property bool compact: width < 750 || height < 570
    // The controller also notifies for style edits. Keep the coverage delegates
    // alive when opacity, font or color changes.
    readonly property string historyKey: JSON.stringify(workbench.lastRunOverlayScreenResults)
    readonly property var historyRecords: JSON.parse(historyKey)
    readonly property int historyScreenWidth: workbench.lastRunOverlayScreenWidth
    readonly property int historyScreenHeight: workbench.lastRunOverlayScreenHeight
    readonly property int captureScreenWidth: workbench.captureDisplayWidth
    readonly property int captureScreenHeight: workbench.captureDisplayHeight
    readonly property bool showExample: viewport.projection.frames.length === 0
    readonly property string placementNote: workbench.lastRunOverlayPlacementNote
    readonly property string sourceLabel: viewport.projection.historical
        ? (workbench.lastRunStatus + " · " + viewport.projection.frames.length + " 处覆盖 · "
           + (placementNote.length > 0 ? "估算屏幕 " : "历史屏幕 ")
           + viewport.projection.screenWidth + " × " + viewport.projection.screenHeight)
        : ((workbench.lastRunAvailable ? workbench.lastRunStatus + " · 未记录可绘制位置" : "尚无上次覆盖结果")
           + " · 所选屏幕 " + viewport.projection.screenWidth + " × " + viewport.projection.screenHeight)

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
                text: record.translatedText.replace(/\s+/g, " ").trim(),
                fullText: record.translatedText
            })
        }

        return frames
    }

    function maskPaths(frames) {
        return frames.map(rect => {
            const right = rect.x + rect.width
            const bottom = rect.y + rect.height
            return [Qt.point(rect.x, rect.y), Qt.point(right, rect.y),
                    Qt.point(right, bottom), Qt.point(rect.x, bottom), Qt.point(rect.x, rect.y)]
        })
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

    function exampleRect(size) {
        const width = Math.min(Math.max(0, size.width - 12), root.compact ? 265 : 344)
        const height = Math.min(Math.max(0, size.height - 12), root.compact ? 38 : 44)
        if (width < 70 || height < 24)
            return null
        return Qt.rect((size.width - width) / 2, (size.height - height) * 0.85, width, height)
    }

    component PreviewScene: Rectangle {
        id: scene

        required property bool interactive
        color: "#aac2c7"

        function pathFor(points) {
            return points.map(point => Qt.point(width * point[0], height * point[1]))
        }

        Rectangle {
            x: scene.width * 0.746
            y: scene.height * 0.075
            width: Math.min(60, scene.width * 0.14, scene.height * 0.24)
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
                    path: scene.pathFor([
                        [0, 0.71], [0.135, 0.44], [0.21, 0.57], [0.40, 0.23],
                        [0.59, 0.58], [0.77, 0.30], [1, 0.60], [1, 1], [0, 1], [0, 0.71]
                    ])
                }
            }
            ShapePath {
                strokeWidth: -1
                fillColor: "#45636a"
                PathPolyline {
                    path: scene.pathFor([
                        [0, 0.67], [0.16, 0.79], [0.37, 0.49], [0.52, 0.67],
                        [0.67, 0.46], [0.83, 0.74], [1, 0.51], [1, 1], [0, 1], [0, 0.67]
                    ])
                }
            }
            ShapePath {
                strokeWidth: -1
                fillColor: "#2c454c"
                PathPolyline {
                    path: scene.pathFor([
                        [0, 0.90], [0.18, 0.77], [0.40, 0.85], [0.57, 0.71],
                        [0.80, 0.82], [1, 0.64], [1, 1], [0, 1], [0, 0.90]
                    ])
                }
            }
        }

        // Fill the combined coverage once, even where recorded boxes overlap.
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillRule: Qt.WindingFill
                fillColor: Qt.rgba(0, 0, 0, root.workbench.overlayOpacity)
                strokeWidth: -1
                PathMultiline { paths: viewport.coveragePaths }
            }
        }

        Repeater {
            model: viewport.projection.frames

            Item {
                id: coverage
                objectName: scene.interactive && root.theme.active ? "overlayLastRunEntry" : ""
                required property var modelData
                readonly property real maskOpacity: root.workbench.overlayOpacity
                x: modelData.x
                y: modelData.y
                width: modelData.width
                height: modelData.height
                clip: true
                // Prefer the smaller box when coverage areas overlap.
                z: 2 - width * height / (scene.width * scene.height)

                Rectangle {
                    anchors.fill: parent
                    color: "transparent"
                    border.color: Qt.rgba(0.10, 0.13, 0.15, 0.40)
                    z: 1
                }

                Shared.OverlaySubtitle {
                    id: historySubtitle
                    objectName: scene.interactive && root.theme.active ? "overlayHistorySubtitle" : ""
                    anchors.fill: parent
                    anchors.leftMargin: Math.min(3, coverage.width * 0.08)
                    anchors.rightMargin: anchors.leftMargin
                    clip: true
                    fontSizeMode: Text.Fit
                    minimumPixelSize: 1
                    wrapMode: Text.Wrap
                    workbench: root.workbench
                    text: coverage.modelData.text
                    subtitlePixelSize: 15
                    activeFocusOnTab: scene.interactive
                    Accessible.ignored: !scene.interactive
                    Accessible.role: Accessible.Button
                    Accessible.name: coverage.modelData.fullText
                    Accessible.description: "查看完整译文"
                    Accessible.onPressAction: showFullText()
                    z: 2

                    function showFullText() {
                        translationDialog.translation = coverage.modelData.fullText
                        Qt.callLater(translationDialog.open)
                    }

                    Keys.onReturnPressed: showFullText()
                    Keys.onEnterPressed: showFullText()
                    Keys.onSpacePressed: showFullText()
                }

                MouseArea {
                    anchors.fill: parent
                    enabled: scene.interactive
                    cursorShape: previewHover.cursorShape
                    z: 3
                    onClicked: historySubtitle.showFullText()
                }
            }
        }

        SampleSubtitle {
            interactive: scene.interactive
            parent: scene.interactive && viewport.example === null ? exampleSlot : scene
            visible: root.showExample && (scene.interactive || viewport.example !== null)
            x: viewport.example?.x ?? 0
            y: viewport.example?.y ?? 0
            width: viewport.example?.width ?? exampleSlot.width
            height: viewport.example?.height ?? exampleSlot.height
        }
    }

    component SampleSubtitle: Rectangle {
        id: example

        required property bool interactive
        objectName: interactive && root.theme.active ? "overlaySampleMask" : ""
        readonly property real maskOpacity: root.workbench.overlayOpacity
        readonly property int nominalSize: root.compact ? 20 : 22
        Accessible.ignored: !interactive
        color: Qt.rgba(0, 0, 0, maskOpacity)
        clip: true

        TextMetrics {
            id: exampleMetrics
            text: exampleSubtitle.text
            font: root.workbench.overlayFontAtSize(root.workbench.overlayFont, example.nominalSize)
        }

        Shared.OverlaySubtitle {
            id: exampleSubtitle
            objectName: example.interactive && root.theme.active ? "overlaySampleSubtitle" : ""
            Accessible.ignored: !example.interactive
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
            readonly property var coveragePaths: root.maskPaths(projection.frames)
            readonly property var example: root.showExample
                                           ? root.exampleRect(projection.size) : null
            Layout.fillWidth: true
            Layout.fillHeight: true

            Item {
                id: landscape
                objectName: root.theme.active ? "overlayCanvas" : ""
                anchors.centerIn: parent
                width: viewport.projection.size.width
                height: viewport.projection.size.height
                clip: true

                PreviewScene {
                    anchors.fill: parent
                    interactive: true
                }

                HoverHandler {
                    id: previewHover
                    objectName: root.theme.active ? "overlayPreviewHover" : ""
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    enabled: root.theme.active && landscape.Window.active
                             && !root.workbenchDialogVisible && !translationDialog.visible
                             && !fontDialog.visible && !textColorDialog.visible && !outlineColorDialog.visible
                    cursorShape: lens.visible ? Qt.BlankCursor : Qt.ArrowCursor
                }

                Item {
                    id: lens
                    objectName: root.theme.active ? "overlayPreviewLens" : ""
                    visible: previewHover.enabled && previewHover.hovered && width > 0 && height > 0
                    enabled: false
                    clip: true

                    readonly property real magnification: 3
                    readonly property point samplePoint: Qt.point(
                        Math.max(0, Math.min(landscape.width, previewHover.point.position.x)),
                        Math.max(0, Math.min(landscape.height, previewHover.point.position.y)))
                    // Keep the magnified point directly below the pointer, including at the edges.
                    readonly property rect sourceRect: Qt.rect(
                        samplePoint.x - (samplePoint.x - x) / magnification,
                        samplePoint.y - (samplePoint.y - y) / magnification,
                        width / magnification, height / magnification)

                    width: Math.min(320, landscape.width * 0.78)
                    height: Math.min(220, landscape.height * 0.78)
                    x: Math.max(0, Math.min(landscape.width - width, samplePoint.x - width / 2))
                    y: Math.max(0, Math.min(landscape.height - height, samplePoint.y - height / 2))

                    Loader {
                        active: lens.visible
                        x: -lens.sourceRect.x * lens.magnification
                        y: -lens.sourceRect.y * lens.magnification
                        width: landscape.width
                        height: landscape.height
                        scale: lens.magnification
                        transformOrigin: Item.TopLeft

                        // Render the same scene at the lens scale on both native and software Qt.
                        sourceComponent: PreviewScene { interactive: false }
                    }

                    Rectangle {
                        anchors.fill: parent
                        color: "transparent"
                        border.color: "#dce6de"
                    }
                }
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
                objectName: root.theme.active ? "overlayPreviewMode" : ""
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
            property int pressedProfileRevision: -1
            readonly property int editableProfileRevision: root.visible && root.theme.active
                && opacitySlider.Window.active && !root.workbenchDialogVisible
                && root.workbench.hasProfile ? root.workbench.profileRevision : -1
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

            onEditableProfileRevisionChanged: pressedProfileRevision = -1
            onMoved: {
                if (editableProfileRevision < 0 || (pressed && pressedProfileRevision !== editableProfileRevision)) {
                    value = Qt.binding(() => root.workbench.overlayOpacity)
                    return
                }
                root.workbench.setOverlayOpacity(value)
                if (pressed)
                    changedDuringGesture = true
            }
            onPressedChanged: {
                if (pressed) {
                    pressedProfileRevision = editableProfileRevision
                    changedDuringGesture = false
                } else {
                    pressedProfileRevision = -1
                    if (changedDuringGesture) {
                        changedDuringGesture = false
                        root.visualAction("projection")
                    }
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
