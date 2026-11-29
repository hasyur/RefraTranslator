import QtQuick

Item {
    id: root

    required property string figureName
    required property url portraitSource
    required property url silhouetteSource
    required property real restX
    required property real restY
    required property real followX
    required property real followY
    required property int followDuration
    property real inkOffsetX: 0
    property real inkOffsetY: 0
    property real facing: 1
    property bool motionEnabled: true

    objectName: "dohnaHomeFigure_" + figureName
    x: root.restX + (root.motionEnabled ? root.followX : 0)
    y: root.restY + (root.motionEnabled ? root.followY : 0)

    Behavior on followX {
        enabled: root.motionEnabled && root.visible
        NumberAnimation {
            duration: root.followDuration
            easing.type: Easing.OutCubic
        }
    }
    Behavior on followY {
        enabled: root.motionEnabled && root.visible
        NumberAnimation {
            duration: root.followDuration
            easing.type: Easing.OutCubic
        }
    }

    Image {
        id: silhouette
        objectName: root.objectName + "Silhouette"
        x: root.inkOffsetX
        y: root.inkOffsetY
        width: root.width
        height: root.height
        source: root.silhouetteSource
        sourceSize: Qt.size(Math.ceil(root.width * 2), Math.ceil(root.height * 2))
        fillMode: Image.Stretch
        smooth: true
        asynchronous: true
        mipmap: true
        transform: Scale {
            xScale: root.facing
            origin.x: silhouette.width / 2
            origin.y: silhouette.height / 2
        }
    }

    Image {
        id: portrait
        objectName: root.objectName + "Portrait"
        anchors.fill: parent
        source: root.portraitSource
        sourceSize: Qt.size(Math.ceil(root.width * 2), Math.ceil(root.height * 2))
        fillMode: Image.Stretch
        smooth: true
        asynchronous: true
        mipmap: true
        mirror: root.facing < 0
    }

}
