pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Shapes
import "../components"

PrismComboBox {
    id: root

    implicitHeight: wrapLabels
                    ? Math.max(36, contentItem.implicitHeight + topPadding + bottomPadding)
                    : 42
    leftPadding: 8
    rightPadding: 20
    background: DohnaInputLine { theme: root.theme; focused: root.activeFocus }

    indicator: Shape {
        x: root.width - width - 5
        y: (root.height - height) / 2
        implicitWidth: 9
        implicitHeight: 6
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeColor: root.enabled ? root.theme.innerInk : root.theme.innerMuted
            strokeWidth: 1.7
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            startX: 1
            startY: 1
            PathLine { x: 4.5; y: 4.5 }
            PathLine { x: 8; y: 1 }
        }
    }
}
