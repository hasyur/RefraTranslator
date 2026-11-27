import QtQuick

Rectangle {
    id: surface

    property bool showRuler: false
    gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0.0; color: "#112745" }
        GradientStop { position: 0.56; color: "#173d70" }
        GradientStop { position: 1.0; color: "#14546a" }
    }

    Canvas {
        anchors.fill: parent
        onPaint: {
            const ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            ctx.fillStyle = "rgba(144, 213, 244, 0.42)"
            for (let x = 16; x < width; x += 24) {
                for (let y = 16; y < height; y += 24)
                    ctx.fillRect(x, y, 1.5, 1.5)
            }
            if (surface.showRuler) {
                ctx.fillStyle = "rgba(143, 219, 249, 0.52)"
                for (let x = 16; x < width; x += 24)
                    ctx.fillRect(x, 0, 1, (x - 16) % 96 === 0 ? 7 : 3)
                for (let y = 16; y < height; y += 24)
                    ctx.fillRect(0, y, (y - 16) % 96 === 0 ? 7 : 3, 1)
            }
        }
    }
}
