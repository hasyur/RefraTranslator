import QtQuick

Item {
    id: root

    readonly property int designWidth: 1280
    readonly property int designHeight: 820
    property bool motionEnabled: true
    property bool scenePresented: false
    property string variant: "normal"
    property real pointerX: 0.5
    property real pointerY: 0.5
    property bool sakuyaSpill: false
    property bool sakuyaSequenceConsumed: false
    property bool sakuyaSequenceFinished: false

    objectName: "dohnaHomeArtwork"
    width: designWidth
    height: designHeight
    clip: true

    function resetPointer() {
        root.pointerX = 0.5
        root.pointerY = 0.5
    }

    function setPointerNormalized(x, y) {
        if (!root.motionEnabled || !root.scenePresented || !root.visible) {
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
        if (!root.motionEnabled || !root.scenePresented || !root.visible
                || root.width <= 0 || root.height <= 0) {
            resetPointer()
            return
        }
        setPointerNormalized(position.x / root.width, position.y / root.height)
    }

    function parallaxX(depth, amplitude) {
        if (!root.motionEnabled || !root.scenePresented || !root.visible)
            return 0
        return (root.pointerX - 0.5) * 2 * amplitude * depth
    }

    function parallaxY(depth, amplitude) {
        if (!root.motionEnabled || !root.scenePresented || !root.visible)
            return 0
        return (root.pointerY - 0.5) * 2 * amplitude * depth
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
        enabled: root.motionEnabled && root.scenePresented && root.visible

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
        x: 0
        y: 0
        width: root.designWidth
        height: root.designHeight
        source: "../assets/home/paper.png"
        sourceSize: Qt.size(root.designWidth, root.designHeight)
        fillMode: Image.Stretch
        smooth: true
        asynchronous: true
        mipmap: true
    }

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
        x: 331.667 + root.parallaxX(0.3, 6)
        y: 79 + root.parallaxY(0.3, 4)
        width: 242.667
        height: 364
        inkOffsetX: -6
        inkOffsetY: -3
        motionEnabled: root.motionEnabled
        portraitSource: "../assets/home/yukari.png"
        silhouetteSource: "../assets/home/yukari-ink.png"
    }

    DohnaHomeFigure {
        figureName: "marisa"
        x: 540 + root.parallaxX(0.42, 6)
        y: 12 + root.parallaxY(0.42, 4)
        width: 307
        height: 280.667
        inkOffsetX: 6
        inkOffsetY: -3
        motionEnabled: root.motionEnabled
        portraitSource: "../assets/home/marisa.png"
        silhouetteSource: "../assets/home/marisa-ink.png"
    }

    DohnaHomeFigure {
        figureName: "sakuya"
        x: (root.variant === "sakuya-tea" ? 850 : 846.667)
           + root.parallaxX(0.58, 6)
        y: (root.variant === "sakuya-tea" ? 83 : 159.667)
           + root.parallaxY(0.58, 4)
        width: root.variant === "sakuya-tea" ? 425 : 325.667
        height: root.variant === "sakuya-tea" ? 390 : 488.333
        inkOffsetX: 5
        inkOffsetY: -3
        motionEnabled: root.motionEnabled
        portraitSource: root.variant === "sakuya-tea"
                        ? (root.sakuyaSpill
                           ? "../assets/home/sakuya-spill.png"
                           : "../assets/home/sakuya-catch.png")
                        : "../assets/home/sakuya.png"
        silhouetteSource: root.variant === "sakuya-tea"
                          ? (root.sakuyaSpill
                             ? "../assets/home/sakuya-spill-ink.png"
                             : "../assets/home/sakuya-catch-ink.png")
                          : "../assets/home/sakuya-ink.png"
    }

    DohnaHomeFigure {
        figureName: "remilia"
        x: 749.667 + root.parallaxX(0.7, 6)
        y: 248 + root.parallaxY(0.7, 4)
        width: 259
        height: 388.667
        inkOffsetX: -4
        inkOffsetY: -3
        motionEnabled: root.motionEnabled
        portraitSource: "../assets/home/remilia.png"
        silhouetteSource: "../assets/home/remilia-ink.png"
    }

    DohnaHomeFigure {
        figureName: "flandre"
        x: 904.333 + root.parallaxX(0.75, 6)
        y: 289 + root.parallaxY(0.75, 4)
        width: 221.333
        height: 331.667
        inkOffsetX: 5
        inkOffsetY: -3
        motionEnabled: root.motionEnabled
        portraitSource: "../assets/home/flandre.png"
        silhouetteSource: "../assets/home/flandre-ink.png"
    }

    DohnaHomeFigure {
        figureName: "cirno"
        x: 82 + root.parallaxX(0.87, 6)
        y: 358.333 + root.parallaxY(0.87, 4)
        width: 233
        height: 289.333
        inkOffsetX: -5
        inkOffsetY: -3
        facing: -1
        motionEnabled: root.motionEnabled
        portraitSource: root.variant === "cirno-fumo"
                        ? "../assets/home/cirno-fumo.png"
                        : "../assets/home/cirno.png"
        silhouetteSource: "../assets/home/cirno-ink.png"
    }

    DohnaHomeFigure {
        figureName: "reimu"
        x: 363 + root.parallaxX(1, 6)
        y: 292.333 + root.parallaxY(1, 4)
        width: 400
        height: 400
        inkOffsetX: 7
        inkOffsetY: -4
        motionEnabled: root.motionEnabled
        portraitSource: "../assets/home/reimu.png"
        silhouetteSource: "../assets/home/reimu-ink.png"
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
