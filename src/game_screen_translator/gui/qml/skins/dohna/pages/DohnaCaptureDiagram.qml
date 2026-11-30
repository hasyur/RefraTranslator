pragma ComponentBehavior: Bound

import QtQuick

Rectangle {
    id: root

    required property var theme
    required property var workbench
    readonly property int displayWidth: workbench.captureDisplayWidth
    readonly property int displayHeight: workbench.captureDisplayHeight
    readonly property bool hasDisplay: displayWidth > 0 && displayHeight > 0
    readonly property real ratio: hasDisplay ? displayWidth / displayHeight : 1
    readonly property int regionWidth: workbench.customRegion ? workbench.captureWidth : displayWidth
    readonly property int regionHeight: workbench.customRegion ? workbench.captureHeight : displayHeight
    readonly property real leftInset: Math.ceil(axisFont.advanceWidth(String(displayHeight))) + 11
    readonly property real rightInset: 8
    readonly property real topInset: axisFont.height + 10
    readonly property real bottomInset: Math.max(sizePlate.height + 8, displayFootnote.height + 12)
    readonly property real availableWidth: Math.max(0, width - leftInset - rightInset)
    readonly property real availableHeight: Math.max(0, height - topInset - bottomInset)

    objectName: theme.active ? "captureGeometrySurface" : ""
    color: "#eae5e4"

    FontMetrics {
        id: axisFont
        font.family: root.theme.monoFont
        font.pixelSize: 11
    }

    Item {
        id: stage
        objectName: root.theme.active ? "captureGeometryStage" : ""
        width: Math.min(root.availableWidth, root.availableHeight * root.ratio)
        height: width / root.ratio
        x: root.leftInset + (root.availableWidth - width) / 2
        y: root.topInset + (root.availableHeight - height) / 2
        visible: root.hasDisplay && width > 0 && height > 0

        Rectangle {
            objectName: root.theme.active ? "captureDisplayOutline" : ""
            anchors.fill: parent
            color: "#faf7f2"
            border.color: root.theme.innerMuted
        }

        Canvas {
            objectName: root.theme.active ? "captureGrid" : ""
            anchors.fill: parent
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onPaint: {
                const context = getContext("2d")
                context.clearRect(0, 0, width, height)
                context.strokeStyle = "#dad5d3"
                context.lineWidth = 1
                context.beginPath()
                for (let column = 1; column < 16; ++column) {
                    const x = Math.floor(column * width / 16) + 0.5
                    context.moveTo(x, 1)
                    context.lineTo(x, height - 1)
                }
                for (let row = 1; row < 9; ++row) {
                    const y = Math.floor(row * height / 9) + 0.5
                    context.moveTo(1, y)
                    context.lineTo(width - 1, y)
                }
                context.stroke()
            }
        }

        Repeater {
            model: [0, 0.25, 0.5, 0.75, 1]
            Text {
                required property real modelData
                objectName: root.theme.active ? "captureAxisTick" : ""
                visible: modelData === 0 || modelData === 1 || stage.width >= 180
                x: modelData * stage.width - modelData * width
                anchors.bottom: stage.top
                anchors.bottomMargin: 4
                text: Math.round(modelData * root.displayWidth)
                color: root.theme.innerMuted
                font: axisFont.font
            }
        }

        Repeater {
            model: [0, 0.5, 1]
            Text {
                required property real modelData
                objectName: root.theme.active ? "captureAxisTick" : ""
                anchors.right: stage.left
                anchors.rightMargin: 5
                y: modelData * (stage.height - height)
                text: Math.round(modelData * root.displayHeight)
                color: root.theme.innerMuted
                font: axisFont.font
            }
        }

        Rectangle {
            id: region
            objectName: root.theme.active ? "captureRegionPreview" : ""
            readonly property real scaleX: stage.width / Math.max(1, root.displayWidth)
            readonly property real scaleY: stage.height / Math.max(1, root.displayHeight)
            x: Math.max(0, Math.min(stage.width - width, root.workbench.captureLeft * scaleX))
            y: Math.max(0, Math.min(stage.height - height, root.workbench.captureTop * scaleY))
            width: Math.min(stage.width, Math.max(1, root.regionWidth * scaleX))
            height: Math.min(stage.height, Math.max(1, root.regionHeight * scaleY))
            color: "#fad3df"
            border.color: "#b82c63"

            Canvas {
                anchors.fill: parent
                anchors.margins: 1
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onPaint: {
                    const context = getContext("2d")
                    context.clearRect(0, 0, width, height)
                    context.strokeStyle = "#efb7ca"
                    context.lineWidth = 1
                    context.beginPath()
                    for (let x = -height; x < width; x += 8) {
                        context.moveTo(x, 0)
                        context.lineTo(x + height, height)
                    }
                    context.stroke()
                }
            }
        }
    }

    Rectangle {
        id: sizePlate
        objectName: root.theme.active ? "captureSizeReadoutPlate" : ""
        readonly property point stagePosition: positionInStage()
        visible: stage.visible
        x: stagePosition.x >= 0 ? stage.x + stagePosition.x : 12
        y: stagePosition.x >= 0 ? stage.y + stagePosition.y : root.height - height - 4
        width: readout.implicitWidth + 14
        height: readout.implicitHeight + 6
        color: root.theme.innerInk

        function positionInStage() {
            if (width > stage.width || height > stage.height)
                return Qt.point(-1, -1)

            const right = region.x + region.width
            const bottom = region.y + region.height
            const centeredX = Math.max(0, Math.min(stage.width - width, (region.x + right - width) / 2))
            const centeredY = Math.max(0, Math.min(stage.height - height, (region.y + bottom - height) / 2))
            const gap = 6

            if (region.width >= width + gap && region.height >= height + gap)
                return Qt.point(centeredX, centeredY)
            if (region.y >= height)
                return Qt.point(centeredX, Math.max(0, region.y - height - gap))
            if (stage.height - bottom >= height)
                return Qt.point(centeredX, Math.min(stage.height - height, bottom + gap))
            if (region.x >= width)
                return Qt.point(Math.max(0, region.x - width - gap), centeredY)
            if (stage.width - right >= width)
                return Qt.point(Math.min(stage.width - width, right + gap), centeredY)
            return Qt.point(-1, -1)
        }

        Text {
            id: readout
            objectName: root.theme.active ? "captureSizeReadout" : ""
            anchors.centerIn: parent
            text: root.regionWidth + " × " + root.regionHeight + " px"
            color: root.theme.innerPaper
            font.family: root.theme.monoFont
            font.pixelSize: 12
            font.bold: true
        }
    }

    Text {
        id: displayFootnote
        visible: root.hasDisplay
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 12
        anchors.bottomMargin: 7
        text: root.displayWidth + " × " + root.displayHeight + " px"
        color: root.theme.innerMuted
        font.family: root.theme.monoFont
        font.pixelSize: 12
    }

    Text {
        visible: !root.hasDisplay
        anchors.centerIn: parent
        text: "没有可用的显示器"
        color: root.theme.innerMuted
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 16
    }
}
