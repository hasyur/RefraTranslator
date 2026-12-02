pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes

Item {
    id: root

    required property var preferences
    readonly property var theme: preferences.theme
    readonly property var workbench: preferences.workbench
    readonly property color ink: preferences.textColor
    readonly property color muted: preferences.mutedColor
    readonly property color focusColor: preferences.focusColor
    required property color ruleColor
    required property color surfaceColor
    required property color keyColor
    required property color keyBorderColor
    required property color keyEdgeColor
    required property color switchColor
    required property color switchBorderColor
    required property color switchThumbColor
    required property color switchOnColor
    required property color switchOnThumbColor
    property bool showSwitchDescriptions: false
    property bool underlineBehavior: false
    property bool underlineRecord: false
    property bool switchesAtBottom: false
    property int headingSize: 16
    property int hotkeyHeight: 88
    property int keyHeight: 44
    property int keyGap: 7
    property int keyPadding: 9
    property int keyWeight: Font.DemiBold
    readonly property int selectorWidth: underlineBehavior
                                        ? Math.ceil(longestBehavior.advanceWidth) + 27
                                        : Math.round(width * 0.58)
    property int switchWidth: 34
    property int switchHeight: 18
    property int thumbSize: 10
    property int switchRowHeight: 67
    readonly property var behaviorValues: ["start_only", "toggle", "toggle_show"]
    readonly property var behaviorLabels: ["仅启动", "启动 / 停止翻译", "启动 / 停止并打开 GUI"]
    readonly property string behaviorHint: "选择翻译已经运行时再次按下全局快捷键的处理方式。"

    objectName: theme.active ? "refraPreferencesSettings" : ""

    function focusCapture() {
        capture.forceActiveFocus(Qt.OtherFocusReason)
    }

    function focusRecord() {
        record.forceActiveFocus(Qt.OtherFocusReason)
    }

    TextMetrics {
        id: longestBehavior
        text: root.behaviorLabels[2]
        font: behaviorSelector.font
    }

    Text {
        id: heading
        text: "全局快捷键"
        color: root.ink
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: root.headingSize
        font.weight: Font.Bold
    }

    RowLayout {
        id: hotkeyRow

        anchors.top: heading.bottom
        width: parent.width
        height: Math.max(root.hotkeyHeight, implicitHeight + 4)
        spacing: 10

        Item {
            id: capture
            objectName: root.theme.active ? "refraHotkeyField" : ""
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(root.keyHeight, display.implicitHeight)
            Accessible.name: "全局翻译快捷键"

            Keys.onShortcutOverride: event => {
                event.accepted = root.preferences.recording
            }
            Keys.onPressed: event => root.preferences.recordHotkey(event)

            Flow {
                id: display
                readonly property string text: root.workbench ? root.workbench.hotkeyPreference : ""
                objectName: root.theme.active ? "refraHotkeyDisplay" : ""
                width: capture.width
                anchors.verticalCenter: parent.verticalCenter
                spacing: root.keyGap
                visible: !root.preferences.recording

                Repeater {
                    model: display.text ? display.text.split("+") : []

                    delegate: Row {
                        id: keySegment
                        required property string modelData
                        required property int index
                        spacing: root.keyGap
                        height: root.keyHeight

                        Text {
                            visible: keySegment.index > 0
                            anchors.verticalCenter: parent.verticalCenter
                            text: "+"
                            color: root.muted
                            font.family: "Segoe UI"
                            font.pixelSize: 13
                        }

                        Rectangle {
                            readonly property string text: keySegment.modelData
                            objectName: root.theme.active ? "refraHotkeyKeycap" + keySegment.index : ""
                            width: Math.max(39, keyLabel.implicitWidth + root.keyPadding * 2)
                            height: root.keyHeight
                            radius: 3
                            color: root.keyEdgeColor

                            Rectangle {
                                width: parent.width
                                height: parent.height - 3
                                radius: 3
                                color: root.keyColor
                                border.color: root.keyBorderColor

                                Text {
                                    id: keyLabel
                                    anchors.centerIn: parent
                                    text: keySegment.modelData
                                    color: root.ink
                                    font.family: "Segoe UI"
                                    font.pixelSize: 19
                                    font.weight: root.keyWeight
                                    font.letterSpacing: -0.4
                                }
                            }
                        }
                    }
                }
            }

            Text {
                objectName: root.theme.active ? "refraHotkeyRecordingHint" : ""
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width
                visible: root.preferences.recording
                text: "按下组合键 · Esc 取消"
                color: root.focusColor
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 13
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
            }

            SettingHint {
                theme: root.theme
                target: capture
                description: "按住 Ctrl、Alt、Shift 或 Win 中的至少一个，再按另一个键，例如 Ctrl+Alt+T。"
                settingKey: "home-hotkey"
            }
        }

        ColumnLayout {
            Layout.alignment: Qt.AlignVCenter
            spacing: 1

            ActionButton {
                id: record
                Layout.alignment: Qt.AlignRight
                objectName: root.theme.active ? "refraHotkeyRecordButton" : ""
                text: "录制快捷键"
                emphasized: true
                onClicked: root.preferences.startRecording()
            }

            ActionButton {
                Layout.alignment: Qt.AlignRight
                objectName: root.theme.active ? "refraHotkeyDefaultButton" : ""
                text: "恢复默认"
                onClicked: root.preferences.restoreHotkey()
            }
        }
    }

    Item {
        id: behaviorRow
        anchors.top: hotkeyRow.bottom
        anchors.topMargin: root.underlineBehavior ? 17 : 0
        width: parent.width
        height: root.underlineBehavior ? 26 : 34

        Text {
            id: behaviorLabel
            anchors.verticalCenter: parent.verticalCenter
            text: "按键行为"
            color: root.ink
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 14

            SettingHint {
                theme: root.theme
                target: behaviorLabel
                description: root.behaviorHint
                settingKey: "home-hotkey-behavior"
                settingPart: "label"
            }
        }

        ComboBox {
            id: behaviorSelector
            objectName: root.theme.active ? "refraHotkeyBehaviorSelector" : ""
            anchors.right: parent.right
            width: root.selectorWidth
            height: parent.height
            leftPadding: root.underlineBehavior ? 3 : 10
            rightPadding: 22
            topPadding: 0
            bottomPadding: 0
            model: root.behaviorLabels
            currentIndex: root.workbench
                          ? Math.max(0, root.behaviorValues.indexOf(root.workbench.hotkeyBehaviorPreference)) : 0
            font.family: root.theme.uiFontFor(displayText)
            font.pixelSize: 13
            Accessible.name: "按键行为"

            onActivated: index => root.workbench.setHotkeyBehavior(root.behaviorValues[index])

            background: Rectangle {
                color: root.underlineBehavior ? "transparent" : root.surfaceColor
                border.color: behaviorSelector.visualFocus ? root.focusColor : root.ruleColor
                border.width: behaviorSelector.visualFocus ? 2 : (root.underlineBehavior ? 0 : 1)

                Rectangle {
                    visible: root.underlineBehavior
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: root.muted
                }
            }

            indicator: Shape {
                x: behaviorSelector.width - width - (root.underlineBehavior ? 5 : 10)
                y: (behaviorSelector.height - height) / 2
                width: 8
                height: 6
                ShapePath {
                    fillColor: "transparent"
                    strokeColor: root.muted
                    strokeWidth: 1.1
                    startX: 0; startY: 1
                    PathLine { x: 4; y: 5 }
                    PathLine { x: 8; y: 1 }
                }
            }

            contentItem: Text {
                text: behaviorSelector.displayText
                color: root.ink
                font: behaviorSelector.font
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }

            delegate: ItemDelegate {
                id: behaviorOption
                required property string modelData
                required property int index
                width: behaviorSelector.width
                height: 34
                highlighted: behaviorSelector.highlightedIndex === index

                contentItem: Text {
                    text: behaviorOption.modelData
                    color: root.ink
                    font: behaviorSelector.font
                    verticalAlignment: Text.AlignVCenter
                }

                background: Rectangle {
                    color: behaviorOption.highlighted
                           ? Qt.tint(root.surfaceColor, Qt.rgba(root.focusColor.r, root.focusColor.g, root.focusColor.b, 0.18))
                           : root.surfaceColor
                }
            }

            popup: Popup {
                y: behaviorSelector.height + 2
                z: 1
                width: behaviorSelector.width
                padding: 1
                implicitHeight: contentItem.implicitHeight + 2

                contentItem: ListView {
                    implicitHeight: contentHeight
                    model: behaviorSelector.popup.visible ? behaviorSelector.delegateModel : null
                    currentIndex: behaviorSelector.highlightedIndex
                }

                background: Rectangle {
                    color: root.surfaceColor
                    border.color: root.ruleColor
                }
            }

            SettingHint {
                theme: root.theme
                target: behaviorSelector
                description: root.behaviorHint
                settingKey: "home-hotkey-behavior"
                enabled: !behaviorSelector.popup.visible
            }
        }
    }

    Column {
        anchors.bottom: root.switchesAtBottom ? parent.bottom : undefined
        anchors.top: root.switchesAtBottom ? undefined : behaviorRow.bottom
        anchors.topMargin: 20
        width: parent.width

        PreferenceSwitch {
            objectName: root.theme.active ? "refraHomeReducedMotionToggle" : ""
            text: "减少界面动效"
            description: "减少页面切换和反馈动画"
            settingKey: "home-motion"
            syncValue: root.workbench ? root.workbench.reducedMotion : false
            onChangeRequested: value => root.workbench.setReducedMotion(value)
        }

        PreferenceSwitch {
            objectName: root.theme.active ? "refraHomeStartupToggle" : ""
            text: "开机自启动"
            description: "登录 Windows 后启动并驻留系统托盘"
            settingKey: "home-startup"
            syncValue: root.workbench ? root.workbench.startWithWindows : false
            onChangeRequested: value => root.workbench.setStartWithWindows(value)
        }
    }

    component ActionButton: Button {
        id: action
        property bool emphasized: false
        implicitWidth: contentItem.implicitWidth
        implicitHeight: emphasized && root.underlineRecord ? 25 : 23
        padding: 0
        hoverEnabled: true

        background: Rectangle {
            color: "transparent"
            border.color: action.visualFocus ? root.focusColor : "transparent"
            border.width: 2

            Rectangle {
                visible: action.emphasized && root.underlineRecord
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 1
                color: root.focusColor
            }
        }

        contentItem: Text {
            text: action.text
            color: action.emphasized || action.hovered ? root.focusColor : root.muted
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: action.emphasized ? 13 : 12
            font.weight: action.emphasized ? Font.Bold : Font.Normal
            verticalAlignment: Text.AlignVCenter
        }
    }

    component PreferenceSwitch: AbstractButton {
        id: setting
        required property string description
        required property string settingKey
        required property bool syncValue
        width: parent.width
        height: root.switchRowHeight
        padding: 0
        checkable: true
        checked: syncValue
        Accessible.role: Accessible.CheckBox
        Accessible.description: description
        signal changeRequested(bool value)

        onToggled: {
            changeRequested(checked)
            // A backend write can fail. Reflect the saved controller state afterwards.
            checked = Qt.binding(() => setting.syncValue)
        }

        background: Rectangle {
            color: "transparent"
            border.color: setting.visualFocus ? root.focusColor : "transparent"
            border.width: 2

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                height: 1
                color: root.ruleColor
            }
        }

        contentItem: Item {
            Column {
                anchors.verticalCenter: parent.verticalCenter
                spacing: 3

                Text {
                    text: setting.text
                    color: root.ink
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }

                Text {
                    visible: root.showSwitchDescriptions
                    text: setting.description
                    color: root.muted
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 12
                }
            }
        }

        SettingHint {
            theme: root.theme
            target: setting
            description: setting.description
            settingKey: setting.settingKey
        }

        indicator: Rectangle {
            x: setting.width - width
            y: (setting.height - height) / 2
            width: root.switchWidth
            height: root.switchHeight
            radius: height / 2
            color: setting.syncValue ? root.switchOnColor : root.switchColor
            border.color: setting.syncValue ? root.switchOnColor : root.switchBorderColor

            Rectangle {
                readonly property real inset: (parent.height - height) / 2
                width: root.thumbSize
                height: width
                radius: width / 2
                x: setting.syncValue ? parent.width - width - inset : inset
                y: inset
                color: setting.syncValue ? root.switchOnThumbColor : root.switchThumbColor
            }
        }
    }
}
