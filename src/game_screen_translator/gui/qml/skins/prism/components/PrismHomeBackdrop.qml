import QtQuick
import QtQuick.Shapes

Item {
    id: root

    required property bool dark
    required property real prismTipX
    required property real prismTipY
    property real startTopY: height * 0.68

    objectName: "prismHomeBackdrop"
    enabled: false
    clip: true

    readonly property real cutLeftY: height * 0.79
    readonly property real cutFootX: width * 0.27
    readonly property real cutFootY: height + 1
    readonly property real cutShoulderX: width * 0.66
    readonly property real cutShoulderY: height * 0.785
    readonly property real fanEndY: Math.max(prismTipY + height * 0.08,
                                              Math.min(startTopY, height))
    readonly property real fanLeftX: prismTipX - width * 0.145
    readonly property real fanRightX: prismTipX + width * 0.17

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.dark ? "#020e48" : "#f5f8ff" }
            GradientStop { position: 0.58; color: root.dark ? "#03104e" : "#f1f6ff" }
            GradientStop { position: 1.0; color: root.dark ? "#020e46" : "#f5f8ff" }
        }
    }

    Shape {
        objectName: "prismHomeBlueField"
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: root.prismTipX; centerY: root.prismTipY
                centerRadius: root.height * 0.52
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: root.dark ? "#9d002bb9" : "#6077b6ff" }
                GradientStop { position: 0.48; color: root.dark ? "#430028a5" : "#2377b6ff" }
                GradientStop { position: 1.0; color: "#000028a5" }
            }
            startX: 0; startY: 0
            PathLine { x: root.width; y: 0 }
            PathLine { x: root.width; y: root.height }
            PathLine { x: 0; y: root.height }
            PathLine { x: 0; y: 0 }
        }

        // The main cut crosses the width of the page and continues below the menu.
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: root.prismTipX; y1: root.prismTipY
                // Measure across the cut, perpendicular to the edge nearest START.
                x2: x1 - (root.cutShoulderY - root.prismTipY) * 0.86
                y2: y1 + (root.cutShoulderX - root.prismTipX) * 0.86
                GradientStop { position: 0.0; color: "#00031a70" }
                GradientStop { position: 0.12; color: root.dark ? "#37031a70" : "#2966a4ff" }
                GradientStop { position: 0.46; color: root.dark ? "#cf041f8e" : "#82599bff" }
                GradientStop { position: 0.70; color: root.dark ? "#a0041872" : "#5c73aaff" }
                GradientStop { position: 1.0; color: root.dark ? "#40001067" : "#28b8d2ff" }
            }
            startX: 0; startY: root.cutLeftY
            PathLine { x: root.prismTipX; y: root.prismTipY }
            PathLine { x: root.cutShoulderX; y: root.cutShoulderY }
            PathLine { x: root.cutFootX; y: root.cutFootY }
            PathLine { x: 0; y: root.cutFootY }
            PathLine { x: 0; y: root.cutLeftY }
        }
    }

    Shape {
        objectName: "prismHomeBlueFacets"
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer

        // The upper-right face and the long lower face meet at the same optical point.
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: root.width * 0.91; y1: root.height * 0.035
                x2: root.width; y2: root.height * 0.205
                GradientStop { position: 0.0; color: root.dark ? "#d40e36ec" : "#7f4393ff" }
                GradientStop { position: 0.30; color: root.dark ? "#7b0827a8" : "#46528fff" }
                GradientStop { position: 0.72; color: root.dark ? "#460829a0" : "#35528fff" }
                GradientStop { position: 1.0; color: root.dark ? "#ac0942ed" : "#77528fff" }
            }
            startX: root.prismTipX; startY: root.prismTipY
            PathLine { x: root.width * 0.977; y: 0 }
            PathLine { x: root.width + 1; y: 0 }
            PathLine { x: root.width + 1; y: root.height * 0.154 }
            PathLine { x: root.prismTipX; y: root.prismTipY }
        }

        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: root.prismTipX; y1: root.prismTipY
                x2: root.width * 0.52; y2: root.height * 0.75
                GradientStop { position: 0.0; color: root.dark ? "#8c0068ff" : "#614197ff" }
                GradientStop { position: 0.31; color: root.dark ? "#710026f4" : "#414183ff" }
                GradientStop { position: 0.72; color: root.dark ? "#1d001b9a" : "#164183ff" }
                GradientStop { position: 1.0; color: "#00001b9a" }
            }
            startX: 0; startY: root.cutLeftY
            PathLine { x: root.prismTipX; y: root.prismTipY }
            PathLine { x: root.width * 0.535; y: root.height * 0.70 }
            PathLine { x: 0; y: root.height * 0.89 }
            PathLine { x: 0; y: root.cutLeftY }
        }
    }

    Shape {
        objectName: "prismHomeLowerFacet"
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: root.width * 0.55; centerY: root.height * 0.86
                centerRadius: root.height * 0.21
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: root.dark ? "#9c0034f5" : "#63528fff" }
                GradientStop { position: 0.49; color: root.dark ? "#420020d0" : "#30528fff" }
                GradientStop { position: 1.0; color: "#000020d0" }
            }
            startX: root.width * 0.19; startY: root.cutFootY
            PathLine { x: root.cutShoulderX; y: root.cutShoulderY - root.height * 0.06 }
            PathLine { x: root.cutShoulderX; y: root.cutShoulderY }
            PathLine { x: root.cutFootX; y: root.cutFootY }
            PathLine { x: root.width * 0.19; y: root.cutFootY }
        }
    }

    Shape {
        objectName: "prismHomeScatteredLight"
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        readonly property real rayOriginX: root.prismTipX
        readonly property real rayOriginY: root.prismTipY

        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: root.prismTipX; y1: root.prismTipY
                x2: root.prismTipX; y2: root.fanEndY
                GradientStop { position: 0.0; color: root.dark ? "#a00066ff" : "#7a237dff" }
                GradientStop { position: 0.36; color: root.dark ? "#8d0057e5" : "#622b83ff" }
                GradientStop { position: 0.72; color: root.dark ? "#810f23b6" : "#4e446aff" }
                GradientStop { position: 1.0; color: "#000f23b6" }
            }
            startX: root.prismTipX; startY: root.prismTipY
            PathLine { x: root.fanLeftX; y: root.fanEndY }
            PathLine { x: root.fanRightX; y: root.fanEndY }
            PathLine { x: root.prismTipX; y: root.prismTipY }
        }

        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: root.prismTipX + root.width * 0.105
                centerY: root.prismTipY + (root.fanEndY - root.prismTipY) * 0.70
                centerRadius: (root.fanEndY - root.prismTipY) * 0.30
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: root.dark ? "#861f00bb" : "#726a41ea" }
                GradientStop { position: 0.50; color: root.dark ? "#511f00bb" : "#415639db" }
                GradientStop { position: 1.0; color: "#001f00bb" }
            }
            startX: root.prismTipX; startY: root.prismTipY
            PathLine { x: root.fanLeftX; y: root.fanEndY }
            PathLine { x: root.fanRightX; y: root.fanEndY }
            PathLine { x: root.prismTipX; y: root.prismTipY }
        }
    }

    Shape {
        objectName: "prismHomeEdgeGlow"
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: root.prismTipX; y1: root.prismTipY
                x2: root.prismTipX; y2: root.fanEndY
                GradientStop { position: 0.0; color: root.dark ? "#721ab1ff" : "#5775b5ff" }
                GradientStop { position: 0.56; color: root.dark ? "#743842ff" : "#57647eff" }
                GradientStop { position: 1.0; color: "#003842ff" }
            }
            startX: root.prismTipX; startY: root.prismTipY
            PathLine { x: root.fanLeftX; y: root.fanEndY }
            PathLine { x: root.fanLeftX + root.width * 0.006; y: root.fanEndY }
            PathLine { x: root.prismTipX; y: root.prismTipY }
        }
    }

    Canvas {
        id: halftone
        objectName: "prismHomeHalftoneDots"
        y: root.height * 0.26
        width: root.width * 0.10
        height: root.height * 0.40
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()

        Connections {
            target: root
            function onDarkChanged() { halftone.requestPaint() }
        }

        onPaint: {
            const context = getContext("2d")
            const spacing = Math.max(4.5, Math.min(8, root.width / 225))
            context.clearRect(0, 0, width, height)
            context.fillStyle = root.dark ? "#06baff" : "#126dff"
            for (let row = 0; row * spacing < height; row++) {
                const y = row * spacing
                const vertical = Math.pow(Math.sin(Math.PI * y / height), 1.6)
                for (let x = (row * 0.37 % 1) * spacing; x < width; x += spacing) {
                    const strength = vertical * Math.pow(1 - x / width, 2.25)
                    if (strength < 0.08)
                        break
                    const radius = spacing * (0.065 + 0.11 * strength)
                    context.globalAlpha = strength * (root.dark ? 0.94 : 0.59)
                    context.beginPath()
                    context.ellipse(x - radius, y - radius, radius * 2, radius * 2)
                    context.fill()
                }
            }
            context.globalAlpha = 1
        }
    }
}
