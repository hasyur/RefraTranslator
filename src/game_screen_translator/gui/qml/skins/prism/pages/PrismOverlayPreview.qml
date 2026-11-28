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
    readonly property real fit: Math.min(width / Math.max(1, canvasWidth),
                                         height / Math.max(1, canvasHeight))

    PrismOverlaySurface {
        objectName: root.theme.active ? "overlayCanvas" : ""
        dark: root.theme.dark
        anchors.centerIn: parent
        width: root.canvasWidth * root.fit
        height: root.canvasHeight * root.fit
        showRuler: true
        clip: true

        Repeater {
            model: root.entries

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
    }
}
