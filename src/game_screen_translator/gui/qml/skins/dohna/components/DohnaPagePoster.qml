pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes

Item {
    id: root

    required property var theme
    required property var page
    required property bool compact
    property alias titleTransform: titleTravel.transform
    readonly property real printWidth: width - (compact ? 4 : 0)
    readonly property bool impactAvailable: Qt.fontFamilies().includes("Impact")

    Canvas {
        id: printSurface
        objectName: root.theme.active ? "dohnaPosterPrint" : ""
        anchors.fill: parent
        antialiasing: true

        onPaint: {
            const ctx = getContext("2d")
            const w = root.printWidth
            const h = height
            if (w <= 0 || h <= 0)
                return
            const base = root.page.paper
            const print = root.page.print

            ctx.reset()
            ctx.save()
            ctx.beginPath()
            ctx.moveTo(0, 0)
            ctx.lineTo(w, 0)
            ctx.lineTo(w * 0.835, h)
            ctx.lineTo(0, h)
            ctx.closePath()
            ctx.clip()

            ctx.fillStyle = base
            ctx.fillRect(0, 0, w, h)

            ctx.fillStyle = print
            ctx.beginPath()
            const nearX = root.compact ? 0.16 : 0.82
            const farX = root.compact ? 0.87 : -0.05
            for (let y = 4; y < h; y += 8) {
                const offset = Math.floor(y / 8) % 2 * 4
                for (let x = offset; x < w; x += 8) {
                    const top = 1 - Math.hypot((x / w - nearX) / 0.52, (y / h - 0.04) / 0.28)
                    const bottom = 1 - Math.hypot((x / w - farX) / 0.45, (y / h - 0.90) / 0.40)
                    const radius = Math.max(top, bottom) * 2.6
                    if (radius > 0.35) {
                        ctx.moveTo(x + radius, y)
                        ctx.arc(x, y, radius, 0, Math.PI * 2)
                    }
                }
            }
            ctx.fill()

            if (root.page.key === "CACHE" || root.page.key === "SETTINGS"
                    || root.page.key === "TRANSLATION") {
                ctx.beginPath()
                for (let stripe = 0; stripe < 4; ++stripe) {
                    const x = w * (0.095 + stripe * 0.044)
                    ctx.moveTo(x, h * 0.48)
                    ctx.lineTo(x + w * 0.018, h * 0.48)
                    ctx.lineTo(x + w * 0.166, h * 0.35)
                    ctx.lineTo(x + w * 0.148, h * 0.35)
                    ctx.closePath()
                }
                ctx.fill()
            } else {
                ctx.strokeStyle = print
                ctx.lineWidth = 2.7
                for (let index = 0; index < 3; ++index) {
                    const radius = w * (0.22 + index * 0.04)
                    ctx.beginPath()
                    ctx.arc(-w * 0.115, h * 0.63, radius, -1.78, 1.26)
                    ctx.stroke()
                }
            }

            const cutX = w * (root.compact ? 0.90 : 0.853)
            const cutY = h * (root.compact ? 0.70 : 0.673)
            const landingY = h * (root.compact ? 0.84 : 0.892)
            ctx.fillStyle = root.theme.innerInk
            ctx.beginPath()
            ctx.moveTo(0, landingY)
            ctx.lineTo(cutX, cutY)
            ctx.lineTo(root.compact ? w : w * 0.80, h)
            ctx.lineTo(0, h)
            ctx.closePath()
            ctx.fill()
            ctx.strokeStyle = base
            ctx.lineWidth = root.compact ? 4 : 6
            ctx.beginPath()
            ctx.moveTo(0, landingY + h * 0.05)
            ctx.lineTo(cutX, cutY + h * 0.05)
            ctx.stroke()
            ctx.restore()
        }

        Connections {
            target: root

            function onPageChanged() { printSurface.requestPaint() }
            function onCompactChanged() { printSurface.requestPaint() }
        }

        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onVisibleChanged: {
            if (visible)
                requestPaint()
        }
    }

    Item {
        id: titleTravel
        objectName: root.theme.active ? "pageHeaderSlice" : ""
        x: root.width * 0.043
        y: root.height * (root.compact ? 0.058 : 0.086)
        width: root.width * 0.92
        height: chinesePlate.y + chinesePlate.height

        Item {
            id: title
            objectName: root.theme.active ? "pageDisplayTitle" : ""
            anchors.fill: parent
            rotation: -5
            transformOrigin: Item.TopLeft

            TextMetrics {
                id: englishMetrics
                font: english.font
                text: english.text
            }

            Text {
                id: english
                objectName: root.theme.active ? "dohnaPosterTitle" : ""
                text: root.page.title
                textFormat: Text.PlainText
                color: root.theme.innerInk
                font.family: root.impactAvailable ? "Impact" : "sans-serif"
                font.weight: root.impactAvailable ? Font.Normal : Font.Black
                font.pixelSize: root.compact
                    ? Math.min(95, root.page.title.length >= 8 ? root.width * 0.16 : Math.max(47, root.width * 0.175))
                    : Math.min(122, root.width * 0.242)
                transform: Scale {
                    xScale: root.width * (root.page.key === "OCR" ? 0.52
                        : !root.compact && root.page.key === "CACHE" ? 0.80 : 0.87)
                        / Math.max(1, englishMetrics.tightBoundingRect.width)
                }
            }

            Shape {
                id: chinesePlate
                x: root.compact ? -1 : -3
                y: Math.round(english.font.pixelSize * 0.87)
                width: chinese.implicitWidth + (root.compact ? 27 : 56)
                height: root.compact ? 33 : 52
                preferredRendererType: Shape.CurveRenderer

                ShapePath {
                    strokeWidth: -1
                    fillColor: root.theme.innerInk
                    startX: root.compact ? 0 : 8
                    startY: 0
                    PathLine { x: chinesePlate.width; y: 0 }
                    PathLine { x: chinesePlate.width - (root.compact ? 0 : 8); y: chinesePlate.height }
                    PathLine { x: 0; y: chinesePlate.height }
                    PathLine { x: root.compact ? 0 : 8; y: 0 }
                }

                Text {
                    id: chinese
                    objectName: root.theme.active ? "pageDisplayTitleLight" : ""
                    anchors.centerIn: parent
                    text: root.page.label
                    textFormat: Text.PlainText
                    color: root.theme.innerPaper
                    font.family: root.theme.innerUiFont
                    font.pixelSize: root.compact ? Math.max(19, Math.min(24, root.width * 0.054)) : 27
                    font.weight: Font.Black
                    rotation: root.compact ? 0 : 5
                }
            }
        }
    }

    Image {
        readonly property real padding: Math.round(figure.sourceSize.width * 0.024) * figure.pixelScale
        x: figure.x - padding
        y: figure.y - padding
        width: sourceSize.width * figure.pixelScale
        height: sourceSize.height * figure.pixelScale
        source: root.visible ? "../assets/home/" + root.page.art + "-poster-edge.png" : ""
        mipmap: true
    }

    Image {
        id: figure
        objectName: root.theme.active ? "dohnaPosterFigure" : ""
        readonly property real pixelScale: sourceSize.width > 0 ? width / sourceSize.width : 0
        readonly property real cropLeft: root.page.art === "cirno" ? 14 : root.page.art === "sakuya" ? 31 : 0
        readonly property real cropRatio: root.page.art === "cirno" ? 466 / 445
            : root.page.art === "sakuya" ? 652 / 611 : 1
        x: root.width * (root.page.left - (root.compact ? 0.07 : 0)) - cropLeft * pixelScale
        y: root.height * (root.compact ? 0.30 : root.page.top)
        width: root.width * root.page.size * (root.compact ? 1.19 : 1) * cropRatio
        height: sourceSize.height * pixelScale
        source: root.visible ? "../assets/home/" + root.page.art + ".png" : ""
        mipmap: true
    }
}
