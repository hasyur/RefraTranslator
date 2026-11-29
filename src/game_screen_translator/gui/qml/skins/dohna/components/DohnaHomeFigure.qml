import QtQuick

Item {
    id: root

    required property string figureName
    required property url portraitSource
    required property url silhouetteSource
    property real inkOffsetX: 0
    property real inkOffsetY: 0
    property real facing: 1
    property bool motionEnabled: true

    objectName: "dohnaHomeFigure_" + figureName

    Behavior on x {
        enabled: root.motionEnabled && root.visible
        NumberAnimation {
            duration: 180
            easing.type: Easing.OutCubic
        }
    }
    Behavior on y {
        enabled: root.motionEnabled && root.visible
        NumberAnimation {
            duration: 180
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
