import QtQuick

QtObject {
    id: theme
    property bool active: true
    property bool dark: true
    readonly property bool dohna: false
    readonly property bool refraStyle: true
    readonly property bool refraDark: dark
    readonly property bool refraLight: !dark
    property bool reducedMotion: false

    readonly property color paper: refraDark ? "#03143b" : "#F7F9FC"
    readonly property color white: refraDark ? "#071d48" : "#FFFFFF"
    readonly property color ink: refraDark ? "#020d27" : "#07162E"
    readonly property color inkRaised: refraDark ? "#061a42" : "#FFFFFF"
    readonly property color panel: refraDark ? "#071a3c" : "#FFFFFF"
    readonly property color line: refraDark ? "#17467e" : "#D5DFED"
    readonly property color lineStrong: refraDark ? "#2871bb" : "#AFC1DC"
    readonly property color text: refraDark ? "#f1f7ff" : "#101A32"
    readonly property color textSoft: refraDark ? "#b8c9e5" : "#435472"
    readonly property color textDim: refraDark ? "#7894bc" : "#72819A"
    readonly property color accent: refraDark ? "#00d9ff" : "#00D9F5"
    readonly property color spectrum: refraDark ? "#ff36c7" : "#FF36C7"
    readonly property color accentText: refraLight ? "#075BFF" : accent
    readonly property color spectrumText: spectrum
    readonly property color violet: refraDark ? "#5e87ff" : "#167BFF"
    readonly property color amber: (dark ? "#ffc857" : "#9b6800")
    readonly property color electric: refraDark ? "#00aaff" : "#075BFF"
    readonly property color glass: refraDark ? "#0a2455" : "#F4F8FF"
    readonly property color glassRaised: refraDark ? "#0c2a61" : "#FFFFFF"
    readonly property color stageShadow: (dark ? "#6b000000" : "#3d253d47")
    readonly property color danger: (dark ? "#ff7f8f" : "#a62d43")
    readonly property color backgroundTop: refraDark ? "#061c51" : paper
    readonly property color backgroundBottom: refraDark ? "#020d2c" : paper
    readonly property color navigationSurface: refraDark ? "#041338" : "#FFFFFF"
    readonly property color navigationText: text
    readonly property color navigationTextDim: textDim
    readonly property color headerSurface: refraDark ? "#05183f" : "#FFFFFF"
    readonly property color workspaceSurface: refraDark ? "#0b1c43" : "#F4F7FC"
    readonly property color workspaceRaised: refraDark ? "#0e2247" : "#EDF3FB"
    readonly property color controlSurface: refraDark ? "#091a38" : "#FFFFFF"
    readonly property color actionSurface: refraDark ? "#173969" : "#DCEBFF"
    readonly property color actionEdge: refraDark ? "#598BB4" : "#5189BD"
    readonly property color inputSurface: refraDark ? "#071c43" : "#F5F8FD"
    readonly property color inputTrack: refraDark ? "#123166" : "#E4ECF8"
    readonly property color previewSurface: refraDark ? "#020d27" : "#F4F8FF"
    readonly property color selectionEdge: accent
    readonly property color buttonPrimary: refraDark ? "#0758dd" : "#075BFF"
    readonly property color buttonPrimaryText: "#ffffff"

    readonly property bool wrapUnavailableBadge: true
    readonly property bool sliderSlanted: true
    readonly property int sliderTrackHeight: 6
    readonly property int sliderTrackBorder: 1
    readonly property int sliderPressedAngle: 0
    readonly property int sliderRestAngle: 0
    readonly property color sliderPressedColor: accent
    readonly property color sliderHandleBorderColor: accent
    readonly property int sliderHandleBorder: 2

    readonly property var displayFonts: [
        "Arial Narrow",
        "Bahnschrift",
        "DIN Alternate",
        "Arial",
        "sans-serif"
    ] 
    readonly property var uiFonts: [
        "Segoe UI Variable",
        "Microsoft YaHei UI",
        "Segoe UI",
        "sans-serif"
    ]
    readonly property var monoFonts: [
        "Cascadia Code",
        "Microsoft YaHei UI",
        "Consolas",
        "monospace"
    ]

    // Single-family aliases keep the existing controls compatible; prominent
    // typography uses the complete stacks above so CJK glyphs never inherit a
    // platform-dependent emergency fallback.
    readonly property string displayFont: displayFonts[0]
    readonly property string uiFont: uiFonts[0]
    readonly property string monoFont: monoFonts[0]
    readonly property string displayCjkFont: "Microsoft YaHei UI"
    readonly property string uiCjkFont: uiFonts[1]
    readonly property string monoCjkFont: monoFonts[1]

    function containsCjk(value) {
        return /[\u2e80-\u9fff\uf900-\ufaff]/.test(String(value))
    }

    function displayFontFor(value) {
        return containsCjk(value) ? displayCjkFont : displayFont
    }

    function uiFontFor(value) {
        return containsCjk(value) ? uiCjkFont : uiFont
    }

    function monoFontFor(value) {
        return containsCjk(value) ? monoCjkFont : monoFont
    }

    function displayTitleSize(viewportWidth) {
        return Math.max(46, Math.min(74, viewportWidth * 0.056))
    }

    readonly property real tertiaryRailOpacity: 0.16

    readonly property int fast: reducedMotion ? 0 : 100
    readonly property int ui: reducedMotion ? 0 : 150
    readonly property int panelMotion: reducedMotion ? 0 : 190
    // Event animations are explicitly gated and stopped by their coordinators.
    // Their durations stay stable while an animation is being stopped; changing
    // a running Qt 6.9 animation's duration to zero can defer its running-state
    // notification even though its visuals have already been hidden.
    readonly property int backgroundMotion: 230
    readonly property int pageMotion: 390
    readonly property int pageSecondaryMotion: 320
    readonly property int pageTertiaryMotion: 260
    readonly property int deviceEntryDelay: 24
    readonly property int startPreludeMotion: 350
    readonly property int startMotion: 900
    readonly property int actionMotion: 520
    readonly property int settleMotion: 460
    readonly property int warningMotion: 780
}
