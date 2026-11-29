import QtQuick
import QtQuick.Controls
import QtQuick.Shapes
import QtQuick.Window
import "../../../shared" as Shared

Button {
    id: root

    required property var theme
    property bool primary: false
    property string settingDescription: ""
    property string settingKey: ""
    property bool quiet: false
    property bool angular: false
    property bool navigation: false
    // Hover previews the selected appearance without changing the current page.
    readonly property bool navigationHighlighted: navigation && enabled && (primary || hovered || visualFocus)
    property string navigationNumber: ""
    property string navigationCode: ""
    property string navigationSubtitle: ""
    property bool navigationCool: false
    property real navigationTilt: 0
    property bool navigationHero: false
    // P3 navigation moves continuously between the compact rail and Home hero.
    property real navigationPresentationProgress: navigationHero ? 1 : 0
    readonly property real navigationHeroProgress: navigationPresentationProgress
    // Measure rendered labels, including the Chinese subtitle, not the hit target.
    readonly property real navigationTextRight: contentItem.x + Math.max(
        navigationTitleLabel.x + navigationTitleLabel.visualWidth,
        navigationSubtitleLabel.x + Math.min(navigationSubtitleLabel.width, navigationSubtitleLabel.contentWidth)
    )
    readonly property real navigationHighlightWidth: navigationTextRight + 24 + 12 * navigationHeroProgress
    // Keep both layers within the title's ink plus padding. The common
    // navigation tilt then keeps adjacent rows clear at short window heights.
    readonly property real heroPlatePad: Math.max(3, navigationHeroFontSize * 0.08)
    readonly property real heroPlateTop: contentItem.y + navigationTitleLabel.y
                                         + navigationTitleLabel.baselineOffset
                                         + navigationTitleLabel.inkBounds.y - heroPlatePad
    readonly property real heroPlateHeight: navigationTitleLabel.inkBounds.height + 2 * heroPlatePad
    function navigationTextCoolColor() {
        const progress = Math.max(0, Math.min(1, root.navigationHeroProgress))
        const base = root.theme.text
        const cool = root.theme.electric
        return Qt.rgba(base.r * (1 - progress) + cool.r * progress,
                       base.g * (1 - progress) + cool.g * progress,
                       base.b * (1 - progress) + cool.b * progress,
                       base.a * (1 - progress) + cool.a * progress)
    }
    property real navigationHeroFontSize: 0
    property bool navigationSlashVisible: false
    property bool p3Action: false
    property bool p3HomeAction: false
    property string p3HomeStartTitle: "START"
    property real p3HomeScale: 1
    property int p3HomeSummaryFontSize: 21
    property string tone: "neutral"

    implicitWidth: Math.max(112, contentItem.implicitWidth + 30)
    implicitHeight: root.navigation ? ( (60 * root.navigationHeroProgress + 66 * (1 - root.navigationHeroProgress))
                                         ) : root.angular ? 38 : 42
    verticalPadding: padding
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    // Rotate the menu control itself so its label and hit target follow the bar.
    rotation: root.navigation ? root.navigationTilt : 0
    scale: (root.down ? 0.994 : root.hovered && root.enabled ? 1.004 : 1)

    Behavior on scale {
        NumberAnimation { duration: root.theme.fast; easing.type: Easing.OutCubic }
    }

    TextMetrics {
        id: navigationTextMetrics
        font: buttonLabel.font
        text: buttonLabel.text
    }

    contentItem: Item {
        implicitWidth: root.navigation
                       ? ( (520 * root.navigationHeroProgress + 160 * (1 - root.navigationHeroProgress))
                          )
                       : buttonLabel.implicitWidth
        implicitHeight: root.navigation
                        ? ( (58 * root.navigationHeroProgress + 64 * (1 - root.navigationHeroProgress))
                           )
                        : buttonLabel.implicitHeight

        TextMetrics {
            id: navigationHeroTitleMetrics
            font: navigationTitleLabel.font
            text: navigationTitleLabel.text
        }

        Text {
            id: buttonLabel
            objectName: root.theme.active ? ("prismButtonLabel") : ""
            anchors.fill: parent
            visible: !root.navigation && !root.p3HomeAction
            text: root.text
            color: !root.enabled ? root.theme.textDim
                  : root.tone === "danger" ? root.theme.danger
                  : root.tone === "accent" ? root.theme.accentText
                  : root.primary ? ( root.theme.buttonPrimaryText)
                  : root.theme.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: root.p3Action
                            ? (root.primary ? 20 : 17)
                            : root.angular ? 14 : 13
            font.weight: root.p3Action ? Font.Bold
                         : Font.DemiBold
            font.letterSpacing: 0.2
            fontSizeMode: Text.FixedSize
            leftPadding: root.p3Action && root.primary ? 35 : 0
            rightPadding: leftPadding
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.NoWrap
            elide: Text.ElideRight
        }

        Item {
            id: homeAction
            visible: root.p3HomeAction
            anchors.fill: parent
            readonly property real scaleFactor: root.p3HomeScale
            readonly property color streakColor: !root.enabled ? root.theme.textDim
                                                 : root.visualFocus || root.hovered ? root.theme.accent
                                                 : root.theme.accentText

            Text {
                objectName: root.theme.active && root.p3HomeAction && root.primary
                            ? "prismHomeStartTitle" : ""
                visible: root.primary
                anchors.left: parent.left
                anchors.right: homeActionLabel.left
                anchors.rightMargin: Math.max(6, 10 * homeAction.scaleFactor)
                height: parent.height
                text: root.p3HomeStartTitle
                color: homeAction.streakColor
                font.family: "Arial Black"
                font.pixelSize: Math.max(63, Math.round(116 * homeAction.scaleFactor))
                font.weight: Font.Black
                font.italic: true
                font.letterSpacing: -4 * homeAction.scaleFactor
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: 40
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignLeft
                rotation: -4
            }

            Text {
                id: homeActionLabel
                objectName: root.theme.active && root.p3HomeAction
                            ? (root.primary ? "prismHomeStartLabel" : "prismHomeApplyLabel") : ""
                anchors.right: parent.right
                anchors.rightMargin: root.primary ? 14 * homeAction.scaleFactor : 0
                height: parent.height
                width: root.primary ? Math.min(implicitWidth, parent.width * 0.47) : implicitWidth
                text: root.text
                color: !root.enabled ? root.theme.textDim
                      : !root.primary && (root.hovered || root.visualFocus) ? root.theme.accentText
                      : root.theme.text
                font.family: root.theme.uiCjkFont
                font.pixelSize: root.primary ? Math.max(23, Math.round(36 * homeAction.scaleFactor))
                                : root.p3HomeSummaryFontSize
                font.weight: root.primary ? Font.Bold : Font.Normal
                fontSizeMode: root.primary ? Text.HorizontalFit : Text.FixedSize
                minimumPixelSize: 15
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignRight
            }

            Shape {
                id: p3HomeActionStreak
                objectName: root.theme.active && root.p3HomeAction ? "prismHomeActionStreak" : ""
                x: root.primary ? parent.width * 0.15 : 0
                y: root.primary ? parent.height * 0.80 : (parent.height - height) / 2
                width: root.primary ? parent.width - x : Math.max(15, 28 * homeAction.scaleFactor)
                height: root.primary ? parent.height * 0.31 : Math.max(3, 5 * homeAction.scaleFactor)
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeColor: "transparent"
                    fillColor: homeAction.streakColor
                    startX: 0
                    startY: p3HomeActionStreak.height
                    PathLine {
                        x: p3HomeActionStreak.width * 0.70
                        y: p3HomeActionStreak.height * 0.18
                    }
                    PathLine { x: p3HomeActionStreak.width; y: 0 }
                    PathLine {
                        x: p3HomeActionStreak.width * 0.80
                        y: p3HomeActionStreak.height * 0.36
                    }
                    PathLine { x: 0; y: p3HomeActionStreak.height }
                }
            }
        }

        Text {
            objectName: root.theme.active ? ("navigationNumberLabel") : ""
            visible: root.navigation
            x: 10 * root.navigationHeroProgress + 7 * (1 - root.navigationHeroProgress)
            y: Math.max(0, (parent.height - height) / 2) * root.navigationHeroProgress
               + 8 * (1 - root.navigationHeroProgress)
            width: 34 * root.navigationHeroProgress + 24 * (1 - root.navigationHeroProgress)
            height: 28 * root.navigationHeroProgress + 18 * (1 - root.navigationHeroProgress)
            text: root.navigationNumber
            color: root.navigationHighlighted ? root.theme.ink
                  : root.navigationHeroProgress > 0.5 ? root.theme.text
                  : root.theme.textDim
            font.family: root.theme.monoFontFor(text)
            font.pixelSize: 16 * root.navigationHeroProgress + 12 * (1 - root.navigationHeroProgress)
            font.weight: Font.DemiBold
            verticalAlignment: Text.AlignVCenter
        }

        Text {
            id: navigationTitleLabel
            objectName: root.theme.active ? ("navigationTitleLabel") : ""
            readonly property rect inkBounds: navigationHeroTitleMetrics.tightBoundingRect
            readonly property real horizontalScale: 1 - 0.18 * root.navigationHeroProgress
            readonly property real visualWidth: Math.min(width, contentWidth) * horizontalScale
            visible: root.navigation
            x: 54 * root.navigationHeroProgress + 37 * (1 - root.navigationHeroProgress)
               
            y: (1 - root.navigationHeroProgress)
               
            width: Math.min((parent.width - x - 8) / horizontalScale,
                              navigationHeroTitleMetrics.tightBoundingRect.width + 6)
                     * root.navigationHeroProgress
                     + Math.max(0, parent.width - x - 10) * (1 - root.navigationHeroProgress)
                   
            height: parent.height * root.navigationHeroProgress + 36 * (1 - root.navigationHeroProgress)
                    
            text: root.text
            color: root.navigationHighlighted ? root.theme.ink
                  : !root.enabled ? root.theme.textDim
                  : root.navigationCool ? root.navigationTextCoolColor()
                  : root.theme.text
            font.family: !root.theme.containsCjk(text)
                         ? "Arial Black" : root.theme.displayFontFor(text)
            font.pixelSize: (root.navigationHeroFontSize > 0
                               ? root.navigationHeroFontSize
                               : Math.max(64, Math.min(96, (root.width - 126) / 5.5)))
                              * root.navigationHeroProgress
                              + Math.max(16, Math.min(28, (root.width - 52)
                                                      / Math.max(5, String(text).length * 0.67)))
                                * (1 - root.navigationHeroProgress)
                            
            font.weight: Font.Black 
            font.italic: true
            transform: Scale { xScale: navigationTitleLabel.horizontalScale }
            font.letterSpacing: (-2.8 * root.navigationHeroProgress
                                   -1.4 * (1 - root.navigationHeroProgress)) 
            fontSizeMode: root.navigation
                          && root.navigationHeroProgress < 0.001
                          ? Text.HorizontalFit : Text.FixedSize
            minimumPixelSize: root.navigation
                              && root.navigationHeroProgress < 0.001 ? 16 : 1
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideNone }

        Text {
            id: navigationSubtitleLabel
            objectName: root.theme.active ? ("navigationSubtitleLabel") : ""
            visible: root.navigation
            opacity: {
                const progress = Math.max(0, Math.min(1, root.navigationHeroProgress))
                const railFadeEnd = 0.12
                const heroFadeStart = 0.88
                if (progress <= railFadeEnd)
                    return 1 - progress / railFadeEnd
                if (progress >= heroFadeStart)
                    return (progress - heroFadeStart) / (1 - heroFadeStart)
                return 0
            }
            x: {
                const heroX = Math.min(parent.width - implicitWidth - 5,
                                       navigationTitleLabel.x + navigationTitleLabel.visualWidth + 12)
                return 37 * (1 - root.navigationHeroProgress) + heroX * root.navigationHeroProgress
            }
            y: 35 * (1 - root.navigationHeroProgress)
            width: {
                const railWidth = Math.max(0, Math.min(parent.width - 37 - 5, implicitWidth))
                const heroWidth = Math.max(0, Math.min(parent.width - x - 5, implicitWidth))
                return railWidth * (1 - root.navigationHeroProgress)
                       + heroWidth * root.navigationHeroProgress
            }
            height: 25 * (1 - root.navigationHeroProgress)
                    + parent.height * root.navigationHeroProgress
            text: root.navigationSubtitle
            color: root.navigationHighlighted ? root.theme.ink
                  : root.navigationCool ? root.navigationTextCoolColor() : root.theme.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: Math.max(16, root.navigationHeroFontSize * 0.36) * root.navigationHeroProgress
                            + 14 * (1 - root.navigationHeroProgress)
            font.weight: Font.Bold
            verticalAlignment: Text.AlignVCenter
            elide: root.navigationHeroProgress > 0.5 ? Text.ElideNone : Text.ElideRight
        }

        Shape {
            id: navigationHeroSlash
            objectName: root.theme.active ? ("navigationHeroSlash") : ""
            visible: root.navigation
                     && root.navigationSlashVisible
                     && (root.navigationHero || root.navigationHeroProgress > 0)
            readonly property real edgePadding: 2
            readonly property real visualX: navigationSubtitleLabel.x + navigationSubtitleLabel.width + 10
            readonly property real visualY: parent.height * 0.80
            x: visualX - edgePadding
            y: visualY - edgePadding
            width: Math.max(0, parent.width - visualX - 5) + edgePadding * 2
            height: 6 + edgePadding * 2
            opacity: (root.navigationHighlighted ? 0.88 : 0.66)
                     * (root.navigationHero ? 1 : root.navigationHeroProgress)
            preferredRendererType: Shape.CurveRenderer
            layer.enabled: true
            layer.smooth: true
            layer.textureSize: Qt.size(
                Math.ceil(width * Math.max(1, Screen.devicePixelRatio) * 2),
                Math.ceil(height * Math.max(1, Screen.devicePixelRatio) * 2)
            )
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.navigationCool ? root.theme.electric : root.theme.accent
                startX: navigationHeroSlash.edgePadding
                startY: navigationHeroSlash.edgePadding + 3
                PathLine {
                    x: Math.max(
                        0,
                        navigationHeroSlash.width
                        - navigationHeroSlash.edgePadding * 2
                        - 24
                    ) + navigationHeroSlash.edgePadding
                    y: navigationHeroSlash.edgePadding
                }
                PathLine {
                    x: navigationHeroSlash.width - navigationHeroSlash.edgePadding
                    y: navigationHeroSlash.edgePadding + 1.4
                }
                PathLine {
                    x: Math.max(
                        0,
                        navigationHeroSlash.width
                        - navigationHeroSlash.edgePadding * 2
                        - 24
                    ) + navigationHeroSlash.edgePadding
                    y: navigationHeroSlash.height - navigationHeroSlash.edgePadding
                }
                PathLine {
                    x: navigationHeroSlash.edgePadding
                    y: navigationHeroSlash.edgePadding + 4
                }
                PathLine {
                    x: navigationHeroSlash.edgePadding
                    y: navigationHeroSlash.edgePadding + 3
                }
            }
        }


    }

    background: Rectangle {
        id: buttonSurface
        clip: !root.navigation
        transform: Translate {
            y: 0
        }
        color: !root.enabled ? "transparent"
              : root.navigation ? "transparent"
              : root.p3Action || root.angular ? "transparent"
              : root.primary ? root.theme.buttonPrimary
              : root.down ? Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.12)
              : root.hovered ? Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.065)
              : root.quiet ? "transparent"
              : root.theme.glassRaised
        border.color: root.navigation || root.p3Action ? "transparent"
                    : root.activeFocus ? root.theme.accent
                    : root.tone === "danger" ? root.theme.danger
                    : root.primary ? root.theme.accent
                    : root.theme.lineStrong
        border.width: root.navigation || root.p3Action || root.angular ? 0
                      : (root.activeFocus ? 2 : root.quiet ? 0 : root.primary ? 1.5 : 1)
        opacity: root.enabled ? 1 : 0.55

        Behavior on color { ColorAnimation { duration: root.theme.ui } }
        Behavior on border.color { ColorAnimation { duration: root.theme.ui } }

        Shape {
            visible: root.angular && !root.navigation && !root.p3Action
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer

            ShapePath {
                strokeColor: root.activeFocus ? root.theme.selectionEdge : "transparent"
                strokeWidth: 1
                fillColor: !root.enabled ? root.theme.inputTrack
                         : root.primary ? root.theme.buttonPrimary
                         : root.hovered ? root.theme.inputTrack : root.theme.actionSurface
                startX: 11; startY: 0
                PathLine { x: buttonSurface.width; y: 0 }
                PathLine { x: Math.max(0, buttonSurface.width - 11); y: buttonSurface.height }
                PathLine { x: 0; y: buttonSurface.height }
                PathLine { x: 11; y: 0 }
            }

            ShapePath {
                strokeColor: "transparent"
                fillColor: !root.enabled ? root.theme.textDim
                         : root.primary ? root.theme.accent : root.theme.actionEdge
                startX: 11; startY: 0
                PathLine { x: 17; y: 0 }
                PathLine { x: 6; y: buttonSurface.height }
                PathLine { x: 0; y: buttonSurface.height }
                PathLine { x: 11; y: 0 }
            }
        }


        Shape {
            id: prismNavigationSidebarMagenta
            objectName: root.theme.active ? ("prismNavigationMagentaOffset") : ""
            visible: root.navigationHighlighted
                     && root.navigationHeroProgress < 1
            opacity: 1 - root.navigationHeroProgress
            readonly property real edgePadding: 3
            x: 10 - edgePadding
            y: 8 - edgePadding
            width: root.navigationHighlightWidth + 2 + edgePadding * 2
            height: Math.max(0, parent.height - 13) + edgePadding * 2
            preferredRendererType: Shape.CurveRenderer
            layer.enabled: true
            layer.smooth: true
            layer.textureSize: Qt.size(
                Math.ceil(width * Math.max(1, Screen.devicePixelRatio) * 2),
                Math.ceil(height * Math.max(1, Screen.devicePixelRatio) * 2)
            )
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.theme.spectrum
                startX: 8 + prismNavigationSidebarMagenta.edgePadding
                startY: prismNavigationSidebarMagenta.edgePadding
                PathLine {
                    x: prismNavigationSidebarMagenta.width - prismNavigationSidebarMagenta.edgePadding
                    y: prismNavigationSidebarMagenta.edgePadding
                }
                PathLine {
                    x: prismNavigationSidebarMagenta.width - prismNavigationSidebarMagenta.edgePadding - 12
                    y: prismNavigationSidebarMagenta.height - prismNavigationSidebarMagenta.edgePadding
                }
                PathLine {
                    x: prismNavigationSidebarMagenta.edgePadding
                    y: prismNavigationSidebarMagenta.height - prismNavigationSidebarMagenta.edgePadding
                }
                PathLine {
                    x: 8 + prismNavigationSidebarMagenta.edgePadding
                    y: prismNavigationSidebarMagenta.edgePadding
                }
            }
        }
        Shape {
            id: prismNavigationSidebarActive
            objectName: root.theme.active ? ("prismNavigationActivePlate") : ""
            visible: root.navigationHighlighted
                     && root.navigationHeroProgress < 1
            opacity: 1 - root.navigationHeroProgress
            readonly property real edgePadding: 3
            x: -edgePadding
            y: 4 - edgePadding
            width: root.navigationHighlightWidth + edgePadding * 2
            height: Math.max(0, parent.height - 10) + edgePadding * 2
            preferredRendererType: Shape.CurveRenderer
            layer.enabled: true
            layer.smooth: true
            layer.textureSize: Qt.size(
                Math.ceil(width * Math.max(1, Screen.devicePixelRatio) * 2),
                Math.ceil(height * Math.max(1, Screen.devicePixelRatio) * 2)
            )
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.theme.accent
                startX: 8 + prismNavigationSidebarActive.edgePadding
                startY: prismNavigationSidebarActive.edgePadding
                PathLine {
                    x: prismNavigationSidebarActive.width - prismNavigationSidebarActive.edgePadding
                    y: prismNavigationSidebarActive.edgePadding
                }
                PathLine {
                    x: prismNavigationSidebarActive.width - prismNavigationSidebarActive.edgePadding - 12
                    y: prismNavigationSidebarActive.height - prismNavigationSidebarActive.edgePadding
                }
                PathLine {
                    x: prismNavigationSidebarActive.edgePadding
                    y: prismNavigationSidebarActive.height - prismNavigationSidebarActive.edgePadding
                }
                PathLine {
                    x: 8 + prismNavigationSidebarActive.edgePadding
                    y: prismNavigationSidebarActive.edgePadding
                }
            }
        }

        Shape {
            id: navigationHeroMagentaShape
            objectName: root.theme.active ? ("prismNavigationHeroMagentaWedge") : ""
            visible: root.navigation
                     && root.navigationHeroProgress > 0
                     && root.navigationHighlighted
            opacity: root.navigationHeroProgress
            readonly property real edgePadding: 4
            x: 13 - edgePadding
            y: root.heroPlateTop + 1 - edgePadding
            width: root.navigationHighlightWidth + edgePadding * 2
            height: root.heroPlateHeight + edgePadding * 2
            preferredRendererType: Shape.CurveRenderer
            layer.enabled: true
            layer.smooth: true
            layer.textureSize: Qt.size(
                Math.ceil(width * Math.max(1, Screen.devicePixelRatio) * 2),
                Math.ceil(height * Math.max(1, Screen.devicePixelRatio) * 2)
            )
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.theme.spectrum
                startX: 18 + navigationHeroMagentaShape.edgePadding
                startY: navigationHeroMagentaShape.edgePadding
                PathLine {
                    x: navigationHeroMagentaShape.width - navigationHeroMagentaShape.edgePadding
                    y: navigationHeroMagentaShape.edgePadding
                }
                PathLine {
                    x: navigationHeroMagentaShape.width - navigationHeroMagentaShape.edgePadding - 32
                    y: navigationHeroMagentaShape.height - navigationHeroMagentaShape.edgePadding
                }
                PathLine {
                    x: navigationHeroMagentaShape.edgePadding
                    y: navigationHeroMagentaShape.height - navigationHeroMagentaShape.edgePadding
                }
                PathLine {
                    x: 18 + navigationHeroMagentaShape.edgePadding
                    y: navigationHeroMagentaShape.edgePadding
                }
            }
        }

        Shape {
            id: navigationHeroActiveShape
            objectName: root.theme.active ? ("prismNavigationHeroActiveWedge") : ""
            visible: root.navigation
                     && root.navigationHeroProgress > 0
                     && root.navigationHighlighted
            opacity: root.navigationHeroProgress
            readonly property real edgePadding: 4
            x: 3 - edgePadding
            y: root.heroPlateTop - edgePadding
            width: root.navigationHighlightWidth + edgePadding * 2
            height: root.heroPlateHeight + edgePadding * 2
            preferredRendererType: Shape.CurveRenderer
            layer.enabled: true
            layer.smooth: true
            layer.textureSize: Qt.size(
                Math.ceil(width * Math.max(1, Screen.devicePixelRatio) * 2),
                Math.ceil(height * Math.max(1, Screen.devicePixelRatio) * 2)
            )
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.theme.accent
                startX: 18 + navigationHeroActiveShape.edgePadding
                startY: navigationHeroActiveShape.edgePadding
                PathLine {
                    x: navigationHeroActiveShape.width - navigationHeroActiveShape.edgePadding
                    y: navigationHeroActiveShape.edgePadding
                }
                PathLine {
                    x: navigationHeroActiveShape.width - navigationHeroActiveShape.edgePadding - 32
                    y: navigationHeroActiveShape.height - navigationHeroActiveShape.edgePadding
                }
                PathLine {
                    x: navigationHeroActiveShape.edgePadding
                    y: navigationHeroActiveShape.height - navigationHeroActiveShape.edgePadding
                }
                PathLine {
                    x: 18 + navigationHeroActiveShape.edgePadding
                    y: navigationHeroActiveShape.edgePadding
                }
            }
        }

        Shape {
            objectName: root.theme.active ? ("prismP3ActionWedge") : ""
            visible: root.p3Action && !root.p3HomeAction && root.enabled
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: root.primary ? "transparent" : root.theme.electric
                strokeWidth: root.primary ? 0 : 1.4
                fillColor: root.primary ? root.theme.buttonPrimary
                          : root.down ? Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.14)
                          : Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.035)
                startX: 18
                startY: 0
                PathLine { x: root.width; y: 0 }
                PathLine { x: root.width - 18; y: root.height }
                PathLine { x: 0; y: root.height }
                PathLine { x: 18; y: 0 }
            }
        }

        Shape {
            id: p3ActionLeadFacet
            objectName: root.theme.active ? ("prismP3ActionLeadFacet") : ""
            visible: root.p3Action && !root.p3HomeAction && root.primary && root.enabled
            x: 0
            y: 0
            width: 32
            height: parent.height
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.theme.accent
                startX: 21
                startY: 0
                PathLine { x: 32; y: 0 }
                PathLine { x: 11; y: p3ActionLeadFacet.height }
                PathLine { x: 0; y: p3ActionLeadFacet.height }
                PathLine { x: 21; y: 0 }
            }
        }

        Text {
            objectName: root.theme.active ? ("prismP3ActionPlayMark") : ""
            visible: root.p3Action && !root.p3HomeAction && root.primary
            x: 22
            y: 0
            width: 28
            height: parent.height
            text: "▶"
            color: root.theme.buttonPrimaryText
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 22
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        Shape {
            objectName: root.theme.active ? ("prismButtonPrimaryFacet") : ""
            visible: root.primary && root.enabled && !root.navigation && !root.angular
                     && !root.p3Action
            anchors.right: parent.right
            anchors.top: parent.top
            width: 14
            height: 11
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: "transparent"
                fillColor: root.theme.accent
                startX: 5
                startY: 0
                PathLine { x: 14; y: 0 }
                PathLine { x: 14; y: 11 }
                PathLine { x: 0; y: 11 }
                PathLine { x: 5; y: 0 }
            }
        }















    }

    Shared.SettingHint {
        theme: root.theme
        target: root
        description: root.settingDescription
        settingKey: root.settingKey
    }

}
