pragma ComponentBehavior: Bound

import QtQuick

Item {
    id: root

    required property var theme
    required property real maskOpacity
    required property var entries
    property bool lastRun: false
    property bool detail: false
    property real canvasWidth: 640
    property real canvasHeight: 360
    readonly property rect viewport: detail
                                     ? Qt.rect(336, 231, 200, 76)
                                     : Qt.rect(0, 0, canvasWidth, canvasHeight)
    readonly property real fit: Math.min(width / viewport.width, height / viewport.height)
    readonly property size sceneSize: Qt.size(canvasWidth * fit, canvasHeight * fit)

    Item {
        anchors.centerIn: parent
        width: root.viewport.width * root.fit
        height: root.viewport.height * root.fit
        clip: true

        Item {
            id: scene
            objectName: root.theme.active && root.lastRun ? "overlayCanvas" : ""
            x: -root.viewport.x * root.fit
            y: -root.viewport.y * root.fit
            width: root.sceneSize.width
            height: root.sceneSize.height
            clip: true

            Image {
                objectName: root.theme.active && !root.detail && !root.lastRun
                            ? "prismOverlaySceneImage" : ""
                anchors.fill: parent
                source: "../assets/overlay-scene.jpg"
                fillMode: Image.PreserveAspectCrop
            }

            Repeater {
                model: root.entries

                Rectangle {
                    id: subtitle
                    required property var modelData
                    objectName: root.theme.active ? (root.lastRun ? "overlayLastRunEntry"
                                                                   : "prismOverlayExampleMask") : ""
                    readonly property real maskOpacity: root.maskOpacity
                    x: modelData.left * root.fit
                    y: modelData.top * root.fit
                    width: Math.max(0, (modelData.right - modelData.left) * root.fit)
                    height: Math.max(0, (modelData.bottom - modelData.top) * root.fit)
                    clip: true
                    color: Qt.rgba(0, 0, 0, maskOpacity)
                    border.color: Qt.rgba(root.theme.accent.r, root.theme.accent.g,
                                          root.theme.accent.b, 0.18)
                    border.width: root.lastRun ? 1 : 0

                    // A pre-blurred matching image keeps the preview identical on software renderers.
                    Image {
                        z: -1
                        x: -subtitle.x
                        y: -subtitle.y
                        width: scene.width
                        height: scene.height
                        source: "../assets/overlay-scene-blurred.jpg"
                        fillMode: Image.PreserveAspectCrop
                    }

                    Text {
                        anchors.fill: parent
                        anchors.margins: 3
                        text: subtitle.modelData.translatedText
                        color: "#f2f7ff"
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: root.lastRun
                                        ? Math.max(9, Math.min(16, subtitle.height * 0.42))
                                        : Math.max(9, 19 * root.fit)
                        font.weight: root.lastRun ? Font.Normal : Font.Bold
                        elide: Text.ElideRight
                        horizontalAlignment: root.lastRun ? Text.AlignLeft : Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }
        }
    }
}
