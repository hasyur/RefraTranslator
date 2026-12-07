import QtQuick

Item {
    id: root

    readonly property int designWidth: 1280
    readonly property int designHeight: 820
    property bool motionEnabled: true
    property bool scenePresented: false
    property string variant: "normal"
    property var artwork: ({})
    property real pointerX: 0.5
    property real pointerY: 0.5
    readonly property bool parallaxEnabled: motionEnabled && scenePresented && visible
    readonly property real parallaxX: parallaxEnabled ? (pointerX - 0.5) * 2 : 0
    readonly property real parallaxY: parallaxEnabled ? (pointerY - 0.5) * 2 : 0
    property bool sakuyaSpill: false
    property bool sakuyaSequenceConsumed: false
    property bool sakuyaSequenceFinished: false

    objectName: "dohnaHomeArtwork"
    width: designWidth
    height: designHeight
    clip: true

    function artworkSource(name) {
        return root.artwork[name] || ""
    }

    function resetPointer() {
        root.pointerX = 0.5
        root.pointerY = 0.5
    }

    function setPointerNormalized(x, y) {
        if (!root.parallaxEnabled) {
            resetPointer()
            return
        }
        root.pointerX = Math.max(0, Math.min(1, x))
        root.pointerY = Math.max(0, Math.min(1, y))
    }

    function startSakuyaSequence() {
        if (root.variant !== "sakuya-tea" || !root.scenePresented || !root.visible
                || root.sakuyaSequenceConsumed)
            return
        root.sakuyaSequenceConsumed = true
        if (!root.motionEnabled) {
            sakuyaTimer.stop()
            root.sakuyaSpill = false
            root.sakuyaSequenceFinished = true
            return
        }
        if (root.sakuyaSequenceFinished)
            return
        root.sakuyaSpill = true
        if (!sakuyaTimer.running)
            sakuyaTimer.start()
    }

    function updatePointer(position) {
        if (!root.parallaxEnabled || root.width <= 0 || root.height <= 0) {
            resetPointer()
            return
        }
        setPointerNormalized(position.x / root.width, position.y / root.height)
    }

    onMotionEnabledChanged: {
        if (!motionEnabled) {
            resetPointer()
            if (variant === "sakuya-tea" && scenePresented && visible) {
                sakuyaTimer.stop()
                sakuyaSpill = false
                sakuyaSequenceConsumed = true
                sakuyaSequenceFinished = true
            }
        }
    }

    onScenePresentedChanged: {
        if (!scenePresented) {
            resetPointer()
            sakuyaTimer.stop()
            if (variant === "sakuya-tea" && sakuyaSequenceConsumed) {
                sakuyaSpill = false
                sakuyaSequenceFinished = true
            }
        } else {
            startSakuyaSequence()
        }
    }

    onVisibleChanged: {
        if (!visible) {
            resetPointer()
            sakuyaTimer.stop()
            if (variant === "sakuya-tea" && sakuyaSequenceConsumed) {
                sakuyaSpill = false
                sakuyaSequenceFinished = true
            }
        } else if (motionEnabled && variant === "sakuya-tea") {
            startSakuyaSequence()
        }
    }

    onVariantChanged: {
        sakuyaTimer.stop()
        sakuyaSequenceConsumed = false
        sakuyaSequenceFinished = false
        if (variant === "sakuya-tea") {
            startSakuyaSequence()
        } else {
            sakuyaSpill = false
        }
    }

    HoverHandler {
        id: hoverHandler
        acceptedDevices: PointerDevice.Mouse
        blocking: false
        enabled: root.parallaxEnabled

        onPointChanged: {
            if (hovered)
                root.updatePointer(point.position)
        }
        onHoveredChanged: {
            if (hovered)
                root.updatePointer(point.position)
            else
                root.resetPointer()
        }
    }

    Image {
        id: paper
        objectName: "dohnaHomePaper"
        anchors.fill: parent
        source: "../assets/home/paper.png"
        sourceSize: Qt.size(root.designWidth, root.designHeight)
        fillMode: Image.PreserveAspectCrop
        smooth: true
        asynchronous: true
        mipmap: true
    }

    Item {
        anchors.centerIn: parent
        width: root.designWidth
        height: root.designHeight

        Image {
            id: wordmark
            objectName: "dohnaHomeWordmark"
            x: 43
            y: 552
            width: 315
            height: 126
            z: 1
            source: "../assets/home/wordmark.png"
            sourceSize: Qt.size(630, 252)
            fillMode: Image.Stretch
            smooth: true
            asynchronous: true
            mipmap: true
        }

        DohnaHomeFigure {
            figureName: "yukari"
            restX: 331.667
            restY: 79
            followX: root.parallaxX * 1.8
            followY: root.parallaxY * 1.1
            followDuration: 210
            width: 242.667
            height: 364
            inkOffsetX: -6
            inkOffsetY: -3
            motionEnabled: root.motionEnabled
            portraitSource: root.artworkSource("yukari.png")
            silhouetteSource: root.artworkSource("yukari-ink.png")
        }

        DohnaHomeFigure {
            figureName: "marisa"
            restX: 540
            restY: 12
            followX: root.parallaxX * 3.0
            followY: root.parallaxY * 1.4
            followDuration: 175
            width: 307
            height: 280.667
            inkOffsetX: 6
            inkOffsetY: -3
            motionEnabled: root.motionEnabled
            portraitSource: root.artworkSource("marisa.png")
            silhouetteSource: root.artworkSource("marisa-ink.png")
        }

        DohnaHomeFigure {
            figureName: "sakuya"
            restX: root.variant === "sakuya-tea" ? 850 : 846.667
            restY: root.variant === "sakuya-tea" ? 83 : 159.667
            followX: root.parallaxX * 3.4
            followY: root.parallaxY * 2.1
            followDuration: 185
            width: root.variant === "sakuya-tea" ? 425 : 325.667
            height: root.variant === "sakuya-tea" ? 390 : 488.333
            inkOffsetX: 5
            inkOffsetY: -3
            motionEnabled: root.motionEnabled
            portraitSource: root.variant === "sakuya-tea"
                            ? (root.sakuyaSpill
                               ? root.artworkSource("sakuya-spill.png")
                               : root.artworkSource("sakuya-catch.png"))
                            : root.artworkSource("sakuya.png")
            silhouetteSource: root.variant === "sakuya-tea"
                              ? (root.sakuyaSpill
                                 ? root.artworkSource("sakuya-spill-ink.png")
                                 : root.artworkSource("sakuya-catch-ink.png"))
                              : root.artworkSource("sakuya-ink.png")
        }

        DohnaHomeFigure {
            figureName: "remilia"
            restX: 749.667
            restY: 248
            followX: root.parallaxX * 3.8
            followY: root.parallaxY * 2.8
            followDuration: 165
            width: 259
            height: 388.667
            inkOffsetX: -4
            inkOffsetY: -3
            motionEnabled: root.motionEnabled
            portraitSource: root.artworkSource("remilia.png")
            silhouetteSource: root.artworkSource("remilia-ink.png")
        }

        DohnaHomeFigure {
            figureName: "flandre"
            restX: 904.333
            restY: 289
            followX: root.parallaxX * 4.4
            followY: root.parallaxY * 2.3
            followDuration: 170
            width: 221.333
            height: 331.667
            inkOffsetX: 5
            inkOffsetY: -3
            motionEnabled: root.motionEnabled
            portraitSource: root.artworkSource("flandre.png")
            silhouetteSource: root.artworkSource("flandre-ink.png")
        }

        DohnaHomeFigure {
            figureName: "cirno"
            restX: 82
            restY: 358.333
            followX: root.parallaxX * 5.2
            followY: root.parallaxY * 3.4
            followDuration: 155
            width: 233
            height: 289.333
            inkOffsetX: -5
            inkOffsetY: -3
            facing: -1
            motionEnabled: root.motionEnabled
            portraitSource: root.variant === "cirno-fumo"
                            ? root.artworkSource("cirno-fumo.png")
                            : root.artworkSource("cirno.png")
            silhouetteSource: root.artworkSource("cirno-ink.png")
        }

        DohnaHomeFigure {
            figureName: "reimu"
            restX: 363
            restY: 292.333
            followX: root.parallaxX * 6.0
            followY: root.parallaxY * 4.0
            followDuration: 150
            width: 400
            height: 400
            inkOffsetX: 7
            inkOffsetY: -4
            motionEnabled: root.motionEnabled
            portraitSource: root.artworkSource("reimu.png")
            silhouetteSource: root.artworkSource("reimu-ink.png")
        }
    }

    Timer {
        id: sakuyaTimer
        objectName: "dohnaHomeSakuyaOneShot"
        interval: 1000
        repeat: false
        onTriggered: {
            root.sakuyaSpill = false
            root.sakuyaSequenceFinished = true
        }
    }
}
