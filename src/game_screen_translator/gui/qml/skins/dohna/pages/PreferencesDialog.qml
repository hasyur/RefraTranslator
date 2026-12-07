pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Shapes
import "../../../shared" as Shared

Shared.WorkbenchPreferences {
    id: root

    readonly property bool compact: parent ? parent.width <= 1050 : false
    readonly property color paper: "#fcf9f1"
    readonly property color pink: "#ff278d"
    readonly property color rule: "#c9c0bf"

    textColor: "#211b29"
    mutedColor: "#6e6470"
    focusColor: "#a80c54"
    shadeColor: "#a8201527"
    width: parent ? Math.min(compact ? 850 : 900, parent.width - (compact ? 40 : 72)) : 850
    height: 496
    initialFocus: dismiss
    settings: settingsPanel

    background: Item {
        Rectangle {
            x: 8; y: 8
            width: parent.width
            height: parent.height
            color: root.textColor
        }
        Rectangle {
            anchors.fill: parent
            color: root.paper
            border.color: root.textColor
            border.width: 2
        }
    }

    contentItem: Item {
        Item {
            x: 32; y: 27
            width: 24; height: 42

            Rectangle {
                x: 4; y: 5
                width: 8; height: 36
                color: root.pink
                transform: Shear { xFactor: -0.25; origin.y: 18 }
            }
            Rectangle {
                x: 15; y: 5
                width: 3; height: 36
                color: root.textColor
                transform: Shear { xFactor: -0.25; origin.y: 18 }
            }
        }

        Text {
            x: 55; y: 24
            text: "工作台偏好"
            color: root.textColor
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 36
            font.weight: Font.Black
            font.letterSpacing: -1.5
        }

        Shared.WorkbenchPreferences.DismissButton {
            id: dismiss
            preferences: root
            anchors.right: parent.right
            anchors.rightMargin: 33
            y: 35
        }

        Rectangle {
            x: 34; y: 90
            width: parent.width - 68
            height: 2
            color: root.textColor
        }

        Item {
            id: body
            objectName: root.theme.active ? "refraPreferencesBody" : ""
            x: 34
            y: 115
            width: parent.width - 68
            height: 290
            readonly property int gap: root.compact ? 26 : 32
            readonly property int leftColumn: Math.round((width - gap) * 1.05 / 2.05)
            readonly property int cardWidth: leftColumn - (root.compact ? 25 : 31)

            Item {
                id: appearance
                objectName: root.theme.active ? "refraPreferencesAppearance" : ""
                width: body.cardWidth
                height: parent.height

                Text {
                    text: "界面皮肤"
                    color: root.textColor
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 20
                    font.weight: Font.Bold
                    font.letterSpacing: -0.5
                }

                Item {
                    id: currentSkin
                    objectName: root.theme.active ? "refraPreferencesCurrentSkin" : ""
                    y: 42
                    width: parent.width
                    height: 97
                    clip: true
                    Accessible.role: Accessible.Graphic
                    Accessible.name: "Dohna 当前皮肤"

                    Rectangle {
                        anchors.fill: parent
                        color: "#ff459d"
                    }

                    Canvas {
                        anchors.fill: parent
                        onWidthChanged: requestPaint()

                        onPaint: {
                            const context = getContext("2d")
                            context.reset()
                            context.beginPath()
                            context.moveTo(0, height * 0.57)
                            context.lineTo(width * 0.56, height * 0.31)
                            context.lineTo(width * 0.46, height)
                            context.lineTo(0, height)
                            context.closePath()
                            context.clip()
                            context.fillStyle = "#aafff7ec"
                            for (let y = 3; y < height; y += 7) {
                                for (let x = 3; x < width * 0.56; x += 7)
                                    context.fillRect(x, y, 2.5, 2.5)
                            }
                        }
                    }

                    Shape {
                        anchors.fill: parent
                        ShapePath {
                            strokeWidth: -1
                            fillColor: root.paper
                            startX: currentSkin.width * 0.67; startY: 0
                            PathLine { x: currentSkin.width * 0.76; y: 0 }
                            PathLine { x: currentSkin.width * 0.60; y: currentSkin.height }
                            PathLine { x: currentSkin.width * 0.51; y: currentSkin.height }
                            PathLine { x: currentSkin.width * 0.67; y: 0 }
                        }
                    }

                    Image {
                        width: 238; height: 238
                        anchors.right: parent.right
                        anchors.rightMargin: -34
                        y: -23
                        rotation: 4
                        fillMode: Image.PreserveAspectFit
                        sourceSize.width: 480
                        mipmap: true
                        source: root.appShell.dohnaArtwork["reimu.png"] || ""
                    }

                    Text {
                        x: 18; y: 6
                        text: "DOHNA"
                        color: root.textColor
                        font.family: "Arial Black"
                        font.pixelSize: 40
                        font.weight: Font.Black
                        font.italic: true
                        font.letterSpacing: -3
                    }

                    Rectangle {
                        x: 18; y: 59
                        width: 78; height: 26
                        color: root.textColor
                        transform: Shear { xFactor: -0.15; origin.y: 13 }

                        Row {
                            id: activeLabel
                            anchors.centerIn: parent
                            spacing: 4
                            transform: Shear { xFactor: 0.15; origin.y: activeLabel.height / 2 }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "✓"
                                color: "#69ecdc"
                                font.family: "Segoe UI"
                                font.pixelSize: 13
                                font.weight: Font.Bold
                            }

                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "当前皮肤"
                                color: "white"
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 11
                                font.weight: Font.Bold
                            }
                        }
                    }

                    Rectangle {
                        anchors.fill: parent
                        color: "transparent"
                        border.width: 2
                        border.color: root.textColor
                    }
                }

                Button {
                    id: alternateSkin
                    objectName: root.theme.active ? "refraPreferencesAlternateSkin" : ""
                    y: 149
                    width: parent.width
                    height: 97
                    text: "Prism"
                    padding: 0
                    hoverEnabled: true
                    Accessible.name: "切换到 Prism 皮肤"

                    contentItem: Item {
                        clip: true

                        Rectangle {
                            anchors.fill: parent
                            color: alternateSkin.hovered ? "#142752" : "#0d1e43"
                        }

                        Image {
                            width: Math.min(238, parent.width * 0.66)
                            height: width * implicitHeight / Math.max(1, implicitWidth)
                            anchors.right: parent.right
                            anchors.rightMargin: -4
                            anchors.verticalCenter: parent.verticalCenter
                            sourceSize.width: 476
                            mipmap: true
                            source: "../../prism/assets/refra-hero-dark.png"
                            fillMode: Image.PreserveAspectFit
                        }

                        Rectangle {
                            width: parent.width * 0.66
                            height: parent.height
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop {
                                    position: 0.66
                                    color: alternateSkin.hovered ? "#142752" : "#0d1e43"
                                }
                                GradientStop { position: 1; color: "#000d1e43" }
                            }
                        }

                        Text {
                            x: 18
                            anchors.verticalCenter: parent.verticalCenter
                            text: alternateSkin.text
                            color: "#e2f6ff"
                            font.family: "Arial Black"
                            font.pixelSize: 35
                            font.weight: Font.Black
                            font.italic: true
                            font.letterSpacing: -1.4
                        }

                        Rectangle {
                            anchors.fill: parent
                            color: "transparent"
                            border.color: alternateSkin.visualFocus ? root.pink : root.textColor
                            border.width: alternateSkin.visualFocus ? 3 : 1
                        }
                    }

                    Shared.SettingHint {
                        theme: root.theme
                        target: alternateSkin
                        description: "选择工作台的视觉皮肤；Dohna 使用固定的明亮配色。"
                        settingKey: "home-skin"
                    }

                    onClicked: root.switchSkin("prism")
                }

                Rectangle {
                    y: 260
                    width: parent.width
                    height: 1
                    color: root.rule
                }

                Text {
                    y: 272
                    text: "界面主题"
                    color: root.textColor
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 14
                }
                Text {
                    objectName: root.theme.active ? "refraPreferencesFixedTheme" : ""
                    anchors.right: parent.right
                    y: 272
                    text: "固定浅色"
                    color: root.mutedColor
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                }
            }

            Rectangle {
                x: body.leftColumn
                width: 1
                height: parent.height
                color: root.rule
            }

            Shared.WorkbenchPreferencesSettings {
                id: settingsPanel
                preferences: root
                x: body.leftColumn + body.gap
                width: body.width - x
                height: body.height
                ruleColor: root.rule
                surfaceColor: root.paper
                keyColor: "#fffdf7"
                keyBorderColor: root.textColor
                keyEdgeColor: root.textColor
                switchColor: "#d6d0d1"
                switchBorderColor: "#aaa1a6"
                switchThumbColor: "#fffdfa"
                switchOnColor: root.textColor
                switchOnThumbColor: "#69ecdc"
                underlineBehavior: true
                underlineRecord: true
                headingSize: 20
                hotkeyHeight: 54
                keyHeight: 41
                keyGap: 5
                keyPadding: 8
                keyWeight: Font.ExtraBold
                switchWidth: 37
                switchHeight: 21
                thumbSize: 13
                switchRowHeight: 46
            }
        }

        Rectangle {
            x: 2
            y: 427
            width: parent.width - 4
            height: 1
            color: root.textColor
        }

        Rectangle {
            x: 2; y: 428
            width: parent.width - 4
            height: parent.height - y - 2
            color: "#f4efe7"

            Text {
                x: 33
                anchors.verticalCenter: parent.verticalCenter
                text: "偏好更改即时生效"
                color: "#726770"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
            }

            Shared.WorkbenchPreferences.FinishButton {
                preferences: root
                fillColor: root.pink
                labelColor: root.textColor
                shadowColor: root.textColor
                width: 118
                height: 38
                anchors.verticalCenter: parent.verticalCenter
                anchors.right: parent.right
                anchors.rightMargin: 31
            }
        }
    }
}
