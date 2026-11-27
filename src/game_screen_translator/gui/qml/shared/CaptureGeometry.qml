    import QtQuick
import QtQuick.Shapes

Rectangle {
    id: root

    required property var theme
    required property var workbench
    readonly property bool prism: !theme.dohna
    readonly property real displayWidth: workbench.captureDisplayWidth
    readonly property real displayHeight: workbench.captureDisplayHeight
    readonly property bool hasDisplay: displayWidth > 0 && displayHeight > 0
    readonly property bool hasCustomRegion: hasDisplay && workbench.customRegion
    readonly property string sizeText: workbench.captureWidth + " × " + workbench.captureHeight
    readonly property string originText: "X " + workbench.captureLeft + "  /  Y " + workbench.captureTop
    readonly property real leftGutter: prism ? Math.min(38, width / 5) : 28
    readonly property real rightGutter: prism ? 8 : 28
    readonly property real scaleFactor: hasDisplay
                                        ? Math.max(0, Math.min(
                                            (width - leftGutter - rightGutter) / displayWidth,
                                            (height - 60) / displayHeight))
                                        : 0

    objectName: theme.active ? "captureGeometrySurface" : ""
    color: prism ? "transparent" : theme.panel
    border.color: theme.line
    border.width: prism ? 0 : 1

    Item {
        id: stage
        objectName: root.theme.active ? "captureGeometryStage" : ""
        width: root.prism ? root.displayWidth * root.scaleFactor : Math.max(0, root.width - 56)
        height: root.prism ? root.displayHeight * root.scaleFactor : Math.max(0, root.height - 56)
        x: root.leftGutter + (root.prism ? (root.width - root.leftGutter - root.rightGutter - width) / 2 : 0)
        y: (root.height - height) / 2
           + (root.prism ? Math.min(14, Math.max(0, (root.height - height) / 2 - 31)) : 0)
        visible: !root.prism || (root.hasDisplay && width > 0 && height > 0)

        Rectangle {
            objectName: root.theme.active ? "captureDisplayOutline" : ""
            anchors.fill: parent
            color: root.prism ? root.theme.workspaceRaised : "transparent"
            border.color: root.theme.line
            border.width: root.prism ? 0 : 1
        }

        Canvas {
            id: dotGrid
            objectName: root.theme.active ? "captureDotGrid" : ""
            anchors.fill: parent
            visible: root.prism
            readonly property color dotColor: root.theme.textDim
            onDotColorChanged: requestPaint()
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()

            onPaint: {
                const ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)
                ctx.fillStyle = dotColor
                ctx.globalAlpha = 0.55
                const spacing = 36
                for (let x = spacing; x < width - 1; x += spacing) {
                    for (let y = spacing; y < height - 1; y += spacing) {
                        ctx.beginPath()
                        ctx.arc(x, y, 1.15, 0, 2 * Math.PI)
                        ctx.fill()
                    }
                }
            }
        }

        Repeater {
            model: root.prism ? [0, 0.5, 1] : []

            Item {
                required property real modelData
                x: modelData * stage.width
                y: 0
                visible: modelData !== 0.5 || stage.width >= 104

                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.top
                    width: 1
                    height: 6
                    color: root.theme.textDim
                    opacity: 0.8
                }
                Text {
                    objectName: root.theme.active ? "captureAxisTick" : ""
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.top
                    anchors.bottomMargin: 11
                    text: Math.round(modelData * root.displayWidth)
                    color: root.theme.textSoft
                    font.family: "Consolas"
                    font.pixelSize: 10
                }
            }
        }

        Repeater {
            model: root.prism ? [0, 0.5, 1] : []

            Item {
                required property real modelData
                x: 0
                y: modelData * stage.height
                visible: modelData !== 0.5 || stage.height >= 72

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.right: parent.left
                    width: 6
                    height: 1
                    color: root.theme.textDim
                    opacity: 0.8
                }
                Text {
                    objectName: root.theme.active ? "captureAxisTick" : ""
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.right: parent.left
                    anchors.rightMargin: 11
                    text: Math.round(modelData * root.displayHeight)
                    color: root.theme.textSoft
                    font.family: "Consolas"
                    font.pixelSize: 10
                }
            }
        }

        Rectangle {
            id: region
            objectName: root.theme.active ? "captureRegionPreview" : ""
            visible: root.hasCustomRegion
            width: Math.min(stage.width, Math.max(root.prism ? 1 : 2,
                    stage.width * root.workbench.captureWidth / Math.max(1, root.displayWidth)))
            height: Math.min(stage.height, Math.max(root.prism ? 1 : 2,
                    stage.height * root.workbench.captureHeight / Math.max(1, root.displayHeight)))
            x: Math.max(0, Math.min(stage.width - width,
                    stage.width * root.workbench.captureLeft / Math.max(1, root.displayWidth)))
            y: Math.max(0, Math.min(stage.height - height,
                    stage.height * root.workbench.captureTop / Math.max(1, root.displayHeight)))
            color: root.prism ? root.theme.buttonPrimary
                               : Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.07)
            gradient: root.prism ? regionFill : null
            border.color: root.theme.accent
            border.width: root.prism ? 0 : 2

            Gradient {
                id: regionFill
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: root.prism ? Qt.tint(root.theme.workspaceRaised, Qt.alpha(root.theme.buttonPrimary, 0.57)) : "transparent" }
                GradientStop { position: 1; color: root.prism ? Qt.tint(root.theme.workspaceRaised, Qt.alpha(root.theme.buttonPrimary, 0.25)) : "transparent" }
            }

            Repeater {
                model: root.prism ? 4 : 0

                Item {
                    required property int index
                    readonly property real span: Math.min(12, region.width / 2, region.height / 2)
                    width: span
                    height: span
                    x: index % 2 === 0 ? 0 : region.width - width
                    y: index < 2 ? 0 : region.height - height

                    Rectangle {
                        width: parent.width
                        height: Math.min(parent.height, 1.7)
                        y: parent.index < 2 ? 0 : parent.height - height
                        color: root.theme.accent
                    }
                    Rectangle {
                        width: Math.min(parent.width, 1.7)
                        height: parent.height
                        x: parent.index % 2 === 0 ? 0 : parent.width - width
                        color: root.theme.accent
                    }
                }
            }
        }

        Item {
            id: readout
            readonly property bool fitsRegion: region.width >= 174 && region.height >= (region.y >= 31 ? 96 : 126)
            readonly property bool tagAbove: region.y >= 31 || (!fitsRegion && region.y + region.height + height > stage.height)
            visible: root.prism && root.hasCustomRegion
            width: fitsRegion ? region.width : Math.max(0, Math.min(root.width - 12, 190))
            height: body.height + originPlate.height
            x: stage.width < width ? (stage.width - width) / 2 : Math.min(region.x, stage.width - width)
            y: fitsRegion ? (tagAbove ? region.y - originPlate.height : region.y)
                           : (tagAbove ? Math.max(-24, region.y - height - 6) : region.y + region.height + 6)

            Shape {
                id: originPlate
                objectName: root.theme.active ? "captureOriginTag" : ""
                width: Math.min(parent.width, originText.implicitWidth + 28)
                height: 29
                preferredRendererType: Shape.CurveRenderer

                ShapePath {
                    strokeWidth: 0
                    fillColor: root.theme.spectrum
                    startX: 0; startY: 3
                    PathLine { x: originPlate.width; y: 3 }
                    PathLine { x: originPlate.width - 10; y: originPlate.height }
                    PathLine { x: 0; y: originPlate.height }
                    PathLine { x: 0; y: 3 }
                }
                ShapePath {
                    strokeWidth: 0
                    fillColor: root.theme.accent
                    startX: 0; startY: 0
                    PathLine { x: originPlate.width - 4; y: 0 }
                    PathLine { x: originPlate.width - 14; y: originPlate.height - 3 }
                    PathLine { x: 0; y: originPlate.height - 3 }
                    PathLine { x: 0; y: 0 }
                }

                Text {
                    id: originText
                    x: 9
                    width: Math.max(0, parent.width - 23)
                    height: parent.height - 3
                    text: root.originText
                    color: root.theme.ink
                    font.family: "Consolas"
                    font.pixelSize: 12
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
            }

            Rectangle {
                id: body
                y: originPlate.height
                width: parent.width
                height: readout.fitsRegion ? 72 : 43
                color: root.prism && !readout.fitsRegion ? root.theme.controlSurface : "transparent"
                border.color: root.theme.lineStrong
                border.width: readout.fitsRegion ? 0 : 1

                Text {
                    visible: readout.fitsRegion
                    x: 20
                    y: 24
                    text: "选区尺寸"
                    color: root.theme.text
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                }

                Text {
                    id: sizeLabel
                    objectName: root.theme.active ? "captureSizeReadout" : ""
                    x: readout.fitsRegion ? 20 : 9
                    y: readout.fitsRegion ? 43 : 2
                    width: Math.max(0, parent.width - x - 28)
                    height: readout.fitsRegion ? 55 : parent.height - 4
                    text: root.sizeText
                    color: root.theme.text
                    font.family: root.theme.displayFontFor(text)
                    font.pixelSize: readout.fitsRegion ? 39 : 22
                    font.weight: Font.Bold
                    font.italic: true
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: 12
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                Text {
                    x: Math.min(parent.width - 22, sizeLabel.x + sizeLabel.contentWidth + 9)
                    anchors.baseline: sizeLabel.baseline
                    text: "px"
                    color: root.theme.textSoft
                    font.family: "Consolas"
                    font.pixelSize: 12
                }
            }
        }

        Text {
            anchors.centerIn: parent
            visible: !root.prism || !root.hasCustomRegion
            text: root.hasCustomRegion ? root.workbench.captureSummary : "整个显示器"
            color: root.theme.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: root.prism ? 18 : 14
            font.weight: root.prism ? Font.DemiBold : Font.Normal
        }
        Text {
            anchors.right: parent.right
            anchors.top: parent.bottom
            anchors.topMargin: 13
            visible: root.prism
            text: root.displayWidth + " × " + root.displayHeight + " px"
            color: root.theme.textSoft
            font.family: "Consolas"
            font.pixelSize: 12
        }
        Text {
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            anchors.margins: 12
            visible: !root.prism
            text: "按比例保存，随分辨率换算 · 非实时画面"
            color: root.theme.textDim
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 13
        }
    }

    Text {
        anchors.centerIn: parent
        visible: root.prism && !root.hasDisplay
        text: "没有可用的显示器"
        color: root.theme.textSoft
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 16
    }
}
