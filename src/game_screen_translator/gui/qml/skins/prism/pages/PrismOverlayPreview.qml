pragma ComponentBehavior: Bound

import QtQuick
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property real maskOpacity
    required property var entries
    required property real canvasWidth
    required property real canvasHeight
    required property bool hasRecordedPreview
    readonly property real fit: Math.min(width / Math.max(1, canvasWidth),
                                         height / Math.max(1, canvasHeight))

    PrismOverlaySurface {
        objectName: root.theme.active ? "overlayCanvas" : ""
        dark: root.theme.dark
        anchors.top: parent.top
        anchors.left: parent.left
        width: root.hasRecordedPreview ? root.canvasWidth * root.fit : root.width
        height: root.hasRecordedPreview ? root.canvasHeight * root.fit : root.height
        clip: true

        Repeater {
            model: root.hasRecordedPreview ? root.entries : []

            Rectangle {
                id: subtitle
                required property var modelData
                objectName: root.theme.active ? "overlayLastRunEntry" : ""
                readonly property real maskOpacity: root.maskOpacity
                x: modelData.left * root.fit
                y: modelData.top * root.fit
                width: Math.max(0, (modelData.right - modelData.left) * root.fit)
                height: Math.max(0, (modelData.bottom - modelData.top) * root.fit)
                clip: true
                color: Qt.rgba(0, 0, 0, maskOpacity)
                border.color: Qt.rgba(root.theme.accent.r, root.theme.accent.g,
                                      root.theme.accent.b, 0.18)
                border.width: 1

                Shared.OverlaySubtitle {
                    anchors.fill: parent
                    anchors.margins: 3
                    workbench: root.workbench
                    text: subtitle.modelData.translatedText
                    subtitlePixelSize: Math.max(9, Math.min(16, subtitle.height * 0.42))
                }
            }
        }

        Rectangle {
            objectName: root.theme.active ? "prismOverlaySampleMask" : ""
            visible: !root.hasRecordedPreview
            anchors.centerIn: parent
            width: Math.min(parent.width * 0.92, sampleMetrics.advanceWidth + 36)
            height: sample.implicitHeight + 16
            color: Qt.rgba(0, 0, 0, root.maskOpacity)

            TextMetrics {
                id: sampleMetrics
                font: sample.font
                text: sample.text
            }

            Shared.OverlaySubtitle {
                id: sample
                objectName: root.theme.active ? "overlaySampleSubtitle" : ""
                anchors.centerIn: parent
                width: Math.max(0, parent.width - 36)
                workbench: root.workbench
                text: "继续游戏　Continue"
                subtitlePixelSize: Math.round(Math.max(24, Math.min(47, root.width * 0.073)))
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                elide: Text.ElideNone
            }
        }
    }
}
