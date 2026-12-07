pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import "../../../shared" as Shared

Shared.WorkbenchPreferences {
    id: root

    required property Item backdropSource
    property int backdropRevision: 0
    readonly property bool dark: theme.dark
    readonly property bool compact: parent ? parent.width <= 1020 : false
    readonly property color panelColor: dark ? "#101c34" : "#f7faff"
    readonly property color rule: dark ? "#30445f" : "#c0d0df"
    readonly property color surface: dark ? "#172c49" : "#eaf1f9"
    readonly property color accentFill: dark ? "#64e5ff" : "#075bdd"
    readonly property color accentLabel: dark ? "#061c2c" : "#ffffff"

    textColor: dark ? "#edf4ff" : "#15263f"
    mutedColor: dark ? "#afc3dd" : "#526885"
    focusColor: dark ? "#6be8ff" : "#075bcc"
    shadeColor: dark ? "#af051224" : "#621d365a"
    width: parent ? Math.min(compact ? 850 : 888, parent.width - (compact ? 40 : 60)) : 850
    height: 536
    initialFocus: dismiss
    settings: settingsPanel

    onOpened: Qt.callLater(captureBackdrop)
    onClosed: {
        backdropRevision++
        backdropImage = ""
    }
    onDarkChanged: {
        backdropRevision++
        backdropImage = ""
        if (opened)
            Qt.callLater(captureBackdrop)
    }

    // Capture only the workbench, below the popup's window overlay.
    function captureBackdrop() {
        if (!opened || !backdropSource.visible || backdropSource.width < 1 || backdropSource.height < 1)
            return
        const revision = ++backdropRevision
        const thumbnail = Qt.size(Math.ceil(backdropSource.width / 3),
                                  Math.ceil(backdropSource.height / 3))
        backdropSource.grabToImage(function(result) {
            if (root.opened && revision === root.backdropRevision)
                root.backdropImage = result.url
        }, thumbnail)
    }

    Connections {
        enabled: root.opened
        target: root.backdropSource
        function onWidthChanged() { Qt.callLater(root.captureBackdrop) }
        function onHeightChanged() { Qt.callLater(root.captureBackdrop) }
    }

    background: Rectangle {
        color: root.panelColor
        border.color: root.rule
    }

    contentItem: Item {
        Text {
            x: 30
            y: (79 - height) / 2
            text: "工作台偏好"
            color: root.textColor
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 30
            font.weight: Font.ExtraBold
            font.letterSpacing: -1
        }

        Shape {
            width: parent.width * 0.43
            height: 2
            ShapePath {
                strokeWidth: -1
                fillGradient: LinearGradient {
                    x2: root.width * 0.43; y2: 0
                    GradientStop { position: 0; color: "#14d9fa" }
                    GradientStop { position: 0.54; color: "#449af6" }
                    GradientStop { position: 0.77; color: "#9274eb" }
                    GradientStop { position: 1; color: "#009274eb" }
                }
                startX: 0; startY: 0
                PathLine { x: root.width * 0.43; y: 0 }
                PathLine { x: root.width * 0.43; y: 2 }
                PathLine { x: 0; y: 2 }
                PathLine { x: 0; y: 0 }
            }
        }

        Shared.WorkbenchPreferences.DismissButton {
            id: dismiss
            preferences: root
            anchors.right: parent.right
            anchors.rightMargin: 30
            y: (79 - height) / 2
        }

        Rectangle {
            x: 1; y: 79
            width: parent.width - 2
            height: 1
            color: root.rule
        }

        Item {
            id: body
            objectName: root.theme.active ? "refraPreferencesBody" : ""
            anchors.left: parent.left
            anchors.right: parent.right
            y: 80
            height: 396
            readonly property int sidePadding: root.compact ? 25 : 30
            readonly property int columnSplit: Math.round(root.width * 0.45)

            Column {
                id: appearance
                objectName: root.theme.active ? "refraPreferencesAppearance" : ""
                x: body.sidePadding
                y: 22
                width: body.columnSplit - x - (root.compact ? 24 : 25)

                Heading { text: "界面皮肤" }
                Item { width: 1; height: 12 }

                Item {
                    id: poster
                    objectName: root.theme.active ? "refraPreferencesCurrentSkin" : ""
                    width: parent.width
                    height: 175
                    clip: true
                    Accessible.role: Accessible.Graphic
                    Accessible.name: "Prism 当前皮肤"

                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            orientation: Gradient.Horizontal
                            GradientStop { position: 0; color: "#0a2044" }
                            GradientStop { position: 0.74; color: "#103b79" }
                            GradientStop { position: 1; color: "#092655" }
                        }
                    }

                    Shape {
                        anchors.fill: parent
                        ShapePath {
                            strokeWidth: -1
                            fillGradient: RadialGradient {
                                centerX: poster.width * 0.77
                                centerY: poster.height * 0.65
                                centerRadius: poster.width * 0.55
                                focalX: centerX; focalY: centerY
                                GradientStop { position: 0; color: "#005eb9" }
                                GradientStop { position: 1; color: "#00005eb9" }
                            }
                            startX: 0; startY: 0
                            PathLine { x: poster.width; y: 0 }
                            PathLine { x: poster.width; y: poster.height }
                            PathLine { x: 0; y: poster.height }
                            PathLine { x: 0; y: 0 }
                        }
                        ShapePath {
                            strokeWidth: -1
                            fillGradient: LinearGradient {
                                x1: poster.width * 0.56; y1: poster.height * 0.45
                                x2: poster.width * 0.62; y2: poster.height * 0.83
                                GradientStop { position: 0; color: "#648dedff" }
                                GradientStop { position: 0.09; color: "#45147eef" }
                                GradientStop { position: 0.70; color: "#00147eef" }
                            }
                            startX: 0; startY: poster.height * 0.78
                            PathLine { x: poster.width; y: poster.height * 0.2 }
                            PathLine { x: poster.width; y: poster.height * 0.53 }
                            PathLine { x: 0; y: poster.height }
                            PathLine { x: 0; y: poster.height * 0.78 }
                        }
                        ShapePath {
                            strokeWidth: 1.5
                            strokeColor: "#688dedff"
                            fillColor: "transparent"
                            startX: 0; startY: poster.height * 0.78
                            PathLine { x: poster.width; y: poster.height * 0.20 }
                        }
                        ShapePath {
                            strokeWidth: -1
                            fillColor: "#5358bcf8"
                            startX: poster.width * 0.58; startY: poster.height * 0.68
                            PathLine { x: poster.width; y: poster.height * 0.02 }
                            PathLine { x: poster.width; y: poster.height * 0.49 }
                            PathLine { x: poster.width * 0.58; y: poster.height * 0.68 }
                        }
                    }

                    Image {
                        width: 285
                        fillMode: Image.PreserveAspectFit
                        anchors.right: parent.right
                        anchors.rightMargin: -43
                        y: -35
                        height: width * implicitHeight / Math.max(1, implicitWidth)
                        rotation: -4
                        sourceSize.width: 380
                        mipmap: true
                        source: "../assets/refra-prism.png"
                    }

                    Row {
                        x: 16; y: 15
                        spacing: 7
                        Rectangle {
                            width: 15; height: 15
                            radius: 8
                            color: "#74efff"

                            Text {
                                anchors.centerIn: parent
                                text: "✓"
                                color: "#0d3048"
                                font.family: "Segoe UI"
                                font.pixelSize: 10
                                font.weight: Font.Bold
                            }
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: "当前皮肤"
                            color: "#dff9ff"
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 12
                        }
                    }

                    Text {
                        x: 16
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 8
                        text: "Prism"
                        color: "white"
                        font.family: "Arial"
                        font.pixelSize: 59
                        font.weight: Font.ExtraBold
                        font.italic: true
                        font.letterSpacing: -4
                    }

                    Rectangle {
                        anchors.fill: parent
                        color: "transparent"
                        border.color: "#639ad2"
                    }
                }

                Item { width: 1; height: 9 }

                Button {
                    id: alternateSkin
                    objectName: root.theme.active ? "refraPreferencesAlternateSkin" : ""
                    text: "Dohna"
                    width: parent.width
                    height: 46
                    padding: 0
                    hoverEnabled: true
                    Accessible.name: "切换到 Dohna 皮肤"

                    background: Rectangle {
                        color: root.surface
                        border.color: alternateSkin.hovered || alternateSkin.visualFocus
                                      ? root.focusColor : root.rule
                        border.width: alternateSkin.visualFocus ? 2 : 1
                    }

                    contentItem: Item {
                        Item {
                            width: 60
                            height: parent.height
                            clip: true

                            Rectangle {
                                anchors.fill: parent
                                color: "#f4499d"
                            }
                            Image {
                                x: -9; y: -9
                                width: 82
                                fillMode: Image.PreserveAspectFit
                                height: width
                                sourceSize.width: 164
                                mipmap: true
                                source: root.appShell.dohnaArtwork["reimu.png"] || ""
                            }
                            Shape {
                                anchors.fill: parent
                                ShapePath {
                                    strokeWidth: -1
                                    fillColor: root.surface
                                    startX: 60; startY: 0
                                    PathLine { x: 60; y: 46 }
                                    PathLine { x: 52; y: 46 }
                                    PathLine { x: 60; y: 0 }
                                }
                            }
                        }

                        Text {
                            x: 72
                            anchors.verticalCenter: parent.verticalCenter
                            text: alternateSkin.text
                            color: root.textColor
                            font.family: "Segoe UI"
                            font.pixelSize: 18
                            font.weight: Font.Bold
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.right: parent.right
                            anchors.rightMargin: 15
                            text: "↗"
                            color: root.mutedColor
                            font.family: "Segoe UI"
                            font.pixelSize: 19
                        }
                    }

                    Shared.SettingHint {
                        theme: root.theme
                        target: alternateSkin
                        description: "选择工作台的视觉皮肤；Dohna 使用固定的明亮配色。"
                        settingKey: "home-skin"
                    }

                    onClicked: root.switchSkin("dohna")
                }

                Item { width: 1; height: 17 }
                Heading { text: "界面主题" }
                Item { width: 1; height: 7 }

                Rectangle {
                    id: themeGroup
                    width: parent.width
                    height: 37
                    color: root.surface
                    border.color: root.rule

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 4
                        spacing: 2

                        ThemeButton {
                            preference: "system"
                            suffix: "System"
                            text: "跟随系统"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1.4
                            Layout.minimumWidth: 0
                        }
                        ThemeButton {
                            preference: "dark"
                            suffix: "Dark"
                            text: "深色"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                        }
                        ThemeButton {
                            preference: "light"
                            suffix: "Light"
                            text: "浅色"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: 0
                        }
                    }

                    Shared.SettingHint {
                        theme: root.theme
                        target: themeGroup
                        description: "选择工作台使用的颜色主题。"
                        settingKey: "home-theme"
                    }
                }
            }

            Rectangle {
                x: body.columnSplit
                height: parent.height
                width: 1
                color: root.rule
            }

            Shared.WorkbenchPreferencesSettings {
                id: settingsPanel
                preferences: root
                x: body.columnSplit + 24
                y: 22
                width: body.width - x - body.sidePadding
                height: 351
                ruleColor: root.rule
                surfaceColor: root.surface
                keyColor: root.dark ? "#203a57" : "#f5faff"
                keyBorderColor: root.rule
                keyEdgeColor: "#6788ae"
                switchColor: root.surface
                switchBorderColor: "#71859b"
                switchThumbColor: root.mutedColor
                switchOnColor: root.accentFill
                switchOnThumbColor: root.accentLabel
                showSwitchDescriptions: true
                switchesAtBottom: true
            }
        }

        Rectangle {
            x: 1; y: body.y + body.height
            width: parent.width - 2
            height: 1
            color: root.rule
        }

        Item {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 59

            Text {
                x: 30
                anchors.verticalCenter: parent.verticalCenter
                text: "偏好更改即时生效"
                color: root.mutedColor
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
            }

            Shared.WorkbenchPreferences.FinishButton {
                preferences: root
                fillColor: root.accentFill
                labelColor: root.accentLabel
                anchors.verticalCenter: parent.verticalCenter
                anchors.right: parent.right
                anchors.rightMargin: 30
            }
        }
    }

    component Heading: Text {
        color: root.textColor
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: 16
        font.weight: Font.Bold
    }

    component ThemeButton: Button {
        id: option
        required property string preference
        required property string suffix
        objectName: root.theme.active ? "refraPreferencesTheme" + suffix : ""
        checkable: true
        checked: root.workbench ? root.workbench.themePreference === preference : false
        padding: 0
        hoverEnabled: true
        Accessible.name: "界面主题 · " + text

        background: Rectangle {
            color: option.checked ? root.accentFill : "transparent"
            border.color: option.visualFocus
                          ? (option.checked ? root.accentLabel : root.focusColor) : "transparent"
            border.width: 2
        }

        contentItem: Text {
            text: option.text
            color: option.checked ? root.accentLabel
                                  : option.hovered ? root.textColor : root.mutedColor
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 13
            font.weight: option.checked ? Font.Bold : Font.Normal
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }

        onClicked: {
            root.workbench.setTheme(preference)
            checked = Qt.binding(() => root.workbench && root.workbench.themePreference === preference)
        }
    }
}
