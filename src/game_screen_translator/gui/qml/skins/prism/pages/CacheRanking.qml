import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes

Item {
    id: root

    required property var theme
    required property var hits
    required property var countLocale

    readonly property int intervals: 4
    readonly property real axisStep: stepFor(hits)
    readonly property real axisMaximum: axisStep * intervals
    readonly property real plotX: Math.round(width * 0.544)
    readonly property real countWidth: Math.min(width * 0.22, Math.max(48, largestCount.advanceWidth + 7))
    readonly property real plotWidth: Math.max(1, width - plotX - countWidth - 3)
    readonly property int ticksHeight: 10
    implicitHeight: ticksHeight + hitRows.implicitHeight

    function stepFor(entries) {
        let maximum = 1
        for (let index = 0; index < entries.length; ++index) {
            const hits = Number(entries[index].hits)
            if (Number.isFinite(hits))
                maximum = Math.max(maximum, hits)
        }
        const step = maximum / intervals
        const magnitude = Math.max(1, Math.pow(10, Math.floor(Math.log10(step))))
        const factors = magnitude === 1 ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10]
        for (const factor of factors) {
            if (factor * magnitude >= step)
                return factor * magnitude
        }
        return magnitude * 10
    }

    function axisLabel(count) {
        if (count >= 1000000000)
            return (count / 1000000000).toFixed(count % 1000000000 === 0 ? 0 : 1) + "B"
        if (count >= 1000000)
            return (count / 1000000).toFixed(count % 1000000 === 0 ? 0 : 1) + "M"
        if (count >= 1000)
            return (count / 1000).toFixed(count % 1000 === 0 ? 0 : 1) + "K"
        return String(count)
    }

    function countText(count) {
        return Number(count).toLocaleString(countLocale, "f", 0)
    }

    TextMetrics {
        id: largestCount
        text: root.countText(root.axisMaximum)
        font.family: root.theme.displayFont
        font.pixelSize: 21
        font.bold: true
        font.italic: true
    }

    Repeater {
        model: root.intervals + 1

        Item {
            required property int index
            x: root.plotX + Math.round(root.plotWidth * index / root.intervals)
            height: root.height

            Text {
                objectName: root.theme.active ? "cacheAxisTick" : ""
                anchors.horizontalCenter: parent.horizontalCenter
                text: root.axisLabel(index * root.axisStep)
                color: root.theme.textSoft
                font.family: root.theme.monoFontFor(text)
                font.pixelSize: 10
            }
            Rectangle {
                anchors.top: parent.top
                anchors.topMargin: root.ticksHeight + 4
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 7
                width: 1
                color: root.theme.line
                opacity: 0.53
            }
        }
    }

    ColumnLayout {
        id: hitRows
        anchors.left: parent.left
        anchors.right: parent.right
        y: root.ticksHeight
        spacing: 0

        Repeater {
            model: root.hits

            Item {
                id: row
                required property int index
                required property var modelData
                readonly property bool leading: index === 0
                readonly property real hitCount: Number(modelData.hits)
                readonly property real barWidth: Math.max(1, root.plotWidth * Math.min(1, hitCount / root.axisMaximum))
                Layout.fillWidth: true
                implicitHeight: Math.max(45, source.implicitHeight + 14)

                Text {
                    x: 3
                    anchors.verticalCenter: parent.verticalCenter
                    text: String(row.index + 1).padStart(2, "0")
                    color: row.leading ? root.theme.accentText : root.theme.textSoft
                    font.family: root.theme.monoFontFor(text)
                    font.pixelSize: 15
                }
                Text {
                    id: source
                    objectName: root.theme.active ? "cacheHitSource-" + row.index : ""
                    x: Math.min(58, row.width * 0.085)
                    width: Math.max(1, root.plotX - x - 18)
                    anchors.verticalCenter: parent.verticalCenter
                    text: String(row.modelData.sourceText)
                    textFormat: Text.PlainText
                    color: root.theme.text
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 17
                    wrapMode: Text.Wrap
                }
                Rectangle {
                    id: bar
                    objectName: root.theme.active ? "cacheHitBar-" + row.index : ""
                    x: root.plotX
                    width: row.barWidth
                    height: 14
                    anchors.verticalCenter: parent.verticalCenter
                    color: row.leading ? root.theme.accentText : root.theme.actionEdge
                    opacity: row.leading ? 0.64 : 0.86
                }
                Shape {
                    visible: row.leading && bar.width > width
                    width: 24
                    height: bar.height
                    anchors.right: bar.right
                    anchors.verticalCenter: bar.verticalCenter
                    preferredRendererType: Shape.CurveRenderer

                    ShapePath {
                        fillColor: root.theme.accentText
                        strokeColor: "transparent"
                        startX: 7; startY: 0
                        PathLine { x: 24; y: 0 }
                        PathLine { x: 24; y: 14 }
                        PathLine { x: 0; y: 14 }
                        PathLine { x: 7; y: 0 }
                    }
                }
                Text {
                    objectName: root.theme.active ? "cacheHitCount-" + row.index : ""
                    x: bar.x + bar.width + 9
                    width: Math.max(0, Math.min(implicitWidth + 3, row.width - x))
                    anchors.verticalCenter: parent.verticalCenter
                    text: root.countText(row.modelData.hits)
                    color: row.leading ? root.theme.text : root.theme.textSoft
                    font.family: root.theme.displayFontFor(text)
                    font.pixelSize: 21
                    font.bold: true
                    font.italic: true
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: 12
                    elide: Text.ElideRight
                    Accessible.name: text + " 次"
                }
            }
        }
    }
}
