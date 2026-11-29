import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import "../components"
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    property bool skinPresented: false
    required property var navigationPages
    readonly property real artScale: Math.min(width / 1551, height / 1014)
    readonly property int summaryFontSize: Math.max(14, Math.round(21 * artScale))
    readonly property var themeValues: ["system", "dark", "light"]
    readonly property var skinValues: ["prism", "dohna"]
    readonly property var hotkeyBehaviorValues: ["start_only", "toggle", "toggle_show"]
    readonly property var hotkeyBehaviorLabels: ["仅启动", "启动 / 停止翻译", "启动 / 停止并打开 GUI"]
    readonly property var p3MenuOffsetFractions: [0.026, 0.028, 0.045, 0.03, 0.05, 0.047, 0.075, 0.07]
    readonly property alias p3NavigationSlots: p3NavigationSlotsRepeater
    readonly property alias p3StartActionSlot: homeStartActionSlot
    readonly property alias p3ApplyActionSlot: homeApplyActionSlot
    readonly property bool hotkeyRecording: appShell.hotkeyRecording
    function openPreferences() {
        refraPreferencesDialog.open()
    }

    function resumeHotkeyCapture() {
        if (!root.hotkeyRecording || !root.skinPresented
                || root.workbench.currentPage !== "HOME")
            return
        
        refraPreferencesDialog.open()
        Qt.callLater(function() { refraHotkeyField.forceActiveFocus() })
    }

    onSkinPresentedChanged: {
        if (skinPresented && hotkeyRecording)
            Qt.callLater(resumeHotkeyCapture)
    }

    function hotkeyKeyName(key) {
        if (key >= Qt.Key_A && key <= Qt.Key_Z)
            return String.fromCharCode(key)
        if (key >= Qt.Key_0 && key <= Qt.Key_9)
            return String.fromCharCode(key)
        if (key >= Qt.Key_F1 && key <= Qt.Key_F24)
            return "F" + (key - Qt.Key_F1 + 1)
        if (key === Qt.Key_Space)
            return "Space"
        if (key === Qt.Key_Tab || key === Qt.Key_Backtab)
            return "Tab"
        if (key === Qt.Key_Return || key === Qt.Key_Enter)
            return "Enter"
        if (key === Qt.Key_Backspace)
            return "Backspace"
        if (key === Qt.Key_Escape
                || key === Qt.Key_Control || key === Qt.Key_Alt
                || key === Qt.Key_Shift || key === Qt.Key_Meta)
            return ""
        if (key === Qt.Key_Insert)
            return "Insert"
        if (key === Qt.Key_Delete)
            return "Delete"
        if (key === Qt.Key_Home)
            return "Home"
        if (key === Qt.Key_End)
            return "End"
        if (key === Qt.Key_PageUp)
            return "PageUp"
        if (key === Qt.Key_PageDown)
            return "PageDown"
        if (key === Qt.Key_Left)
            return "Left"
        if (key === Qt.Key_Right)
            return "Right"
        if (key === Qt.Key_Up)
            return "Up"
        if (key === Qt.Key_Down)
            return "Down"
        return ""
    }

    function recordHotkey(event) {
        if (!root.hotkeyRecording)
            return
        event.accepted = true
        if (event.isAutoRepeat)
            return
        if (event.key === Qt.Key_Escape) {
            root.appShell.setHotkeyRecording(false)
            return
        }
        var keyName = root.hotkeyKeyName(event.key)
        if (keyName.length === 0)
            return
        var modifiers = []
        if ((event.modifiers & Qt.ControlModifier) !== 0)
            modifiers.push("Ctrl")
        if ((event.modifiers & Qt.AltModifier) !== 0)
            modifiers.push("Alt")
        if ((event.modifiers & Qt.ShiftModifier) !== 0)
            modifiers.push("Shift")
        if ((event.modifiers & Qt.MetaModifier) !== 0)
            modifiers.push("Win")
        if (modifiers.length === 0)
            return
        root.appShell.setHotkeyRecording(false)
        root.workbench.setHotkey(modifiers.join("+") + "+" + keyName)
    }

    PrismDialog {
        id: createProfileDialog
        objectName: root.theme.active ? ("createProfileDialog") : ""
        surfaceName: "createProfileDialog"
        theme: root.theme
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "新建游戏配置"
        acceptText: "创建并切换"
        rejectText: "取消"
        acceptEnabled: profileName.text.trim().length > 0
        width: 420

        Text {
            text: "为不同游戏保存独立的区域、术语与提示词。"
            color: root.theme.textSoft
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 15
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        PrismTextField {
            id: profileName
            objectName: root.theme.active ? ("createProfileNameField") : ""
            theme: root.theme
            accessibleName: "新游戏配置名称"
            placeholderText: "例如：游戏名称"
            Layout.fillWidth: true
            onAccepted: {
                if (createProfileDialog.acceptEnabled)
                    createProfileDialog.accept()
            }
        }

        onOpened: profileName.forceActiveFocus()
        onClosed: profileName.clear()
        onAccepted: root.workbench.createProfile(profileName.text.trim())
    }

    PrismDialog {
        id: deleteProfileDialog
        objectName: root.theme.active ? ("deleteProfileDialog") : ""
        surfaceName: "deleteProfileDialog"
        property string profileId: ""
        property string profileName: ""
        theme: root.theme
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "删除游戏配置"
        acceptText: "删除配置"
        acceptTone: "danger"
        rejectText: "取消"
        acceptEnabled: root.workbench.hasProfile && !root.workbench.running
                       && root.workbench.runPhase !== "stopping"
        width: 420

        Text {
            text: "确定删除“" + deleteProfileDialog.profileName
                  + "”？该配置的设置、术语表、翻译缓存、手动修正和运行快照将一并删除，无法撤销。"
            color: root.theme.textSoft
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 15
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        onAccepted: root.workbench.deleteProfileById(profileId)
    }

    PrismDialog {
        id: refraPreferencesDialog
        objectName: root.theme.active ? ("refraPreferencesDialog") : ""
        surfaceName: "refraPreferencesDialog"
        theme: root.theme
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "工作台偏好"
        acceptText: "完成"
        showRejectButton: false
        width: Math.min(650, root.width - 54)

        ScrollView {
            objectName: root.theme.active ? ("refraPreferencesScroll") : ""
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(470, root.height - 280)
            clip: true
            ScrollBar.vertical: Shared.PrismScrollBar { theme: root.theme }

            ColumnLayout {
                width: parent.width
                spacing: 12

                SectionHeader {
                    theme: root.theme
                    title: "外观"
                    meta: "APPEARANCE"
                    Layout.fillWidth: true
                }
                PrismComboBox {
                    objectName: root.theme.active ? ("refraHomeSkinSelector") : ""
                    theme: root.theme
                    accessibleName: "界面皮肤"
                    settingDescription: "选择工作台的视觉皮肤；Dohna 使用固定的明亮配色。"
                    settingKey: "home-skin"
                    model: ["Prism", "Dohna"]
                    currentIndex: root.workbench.skinPreference === "dohna" ? 1 : 0
                    Layout.fillWidth: true
                    onActivated: index => {
                        root.workbench.setSkin(index === 1 ? "dohna" : "prism")
                        refraPreferencesDialog.close()
                    }
                }
                PrismComboBox {
                    objectName: root.theme.active ? ("refraHomeThemeSelector") : ""
                    theme: root.theme
                    accessibleName: "界面主题"
                    settingDescription: "选择工作台使用的颜色主题。"
                    settingKey: "home-theme"
                    model: ["跟随系统", "深色", "浅色"]
                    currentIndex: Math.max(0, root.themeValues.indexOf(root.workbench.themePreference))
                    enabled: root.workbench.skinPreference !== "dohna"
                    Layout.fillWidth: true
                    onActivated: index => {
                        if (index >= 0 && index < root.themeValues.length)
                            root.workbench.setTheme(root.themeValues[index])
                        refraPreferencesDialog.close()
                    }
                }
                PrismToggle {
                    objectName: root.theme.active ? ("refraHomeReducedMotionToggle") : ""
                    theme: root.theme
                    text: "减少界面动效"
                    settingDescription: "减少页面切换和反馈动画。"
                    settingKey: "home-motion"
                    checked: root.workbench.reducedMotion
                    Layout.fillWidth: true
                    onToggled: root.workbench.setReducedMotion(checked)
                }
                PrismToggle {
                    objectName: root.theme.active ? ("refraHomeStartupToggle") : ""
                    theme: root.theme
                    text: "开机自启动"
                    settingDescription: "Windows 登录后静默启动 RefraTranslator，并在系统托盘驻留。"
                    settingKey: "home-startup"
                    checked: root.workbench.startWithWindows
                    Layout.fillWidth: true
                    onToggled: root.workbench.setStartWithWindows(checked)
                }

                SectionHeader {
                    theme: root.theme
                    title: "全局快捷键"
                    meta: "HOTKEY"
                    Layout.fillWidth: true
                    Layout.topMargin: 6
                }
                Item {
                    id: refraHotkeyField
                    objectName: root.theme.active ? ("refraHotkeyField") : ""
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    focus: root.hotkeyRecording
                    activeFocusOnTab: true
                    Accessible.name: "全局翻译快捷键"
                    Keys.onPressed: event => root.recordHotkey(event)
                    Rectangle {
                        anchors.fill: parent
                        color: root.theme.inputSurface
                        border.color: refraHotkeyField.activeFocus ? root.theme.selectionEdge : root.theme.lineStrong
                        border.width: refraHotkeyField.activeFocus ? 2 : 1
                        Text {
                            objectName: root.theme.active ? ("refraHotkeyDisplay") : ""
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            text: root.workbench.hotkeyPreference
                            color: root.theme.text
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 15
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                    Shared.SettingHint {
                        theme: root.theme
                        target: refraHotkeyField
                        description: "按住 Ctrl、Alt、Shift 或 Win 中的至少一个，再按另一个键，例如 Ctrl+Alt+T。"
                        settingKey: "home-hotkey"
                    }
                }
                PrismComboBox {
                    objectName: root.theme.active ? ("refraHotkeyBehaviorSelector") : ""
                    theme: root.theme
                    accessibleName: "快捷键行为"
                    settingDescription: "选择翻译已经运行时再次按下全局快捷键的处理方式。"
                    settingKey: "home-hotkey-behavior"
                    model: root.hotkeyBehaviorLabels
                    currentIndex: Math.max(0, root.hotkeyBehaviorValues.indexOf(root.workbench.hotkeyBehaviorPreference))
                    Layout.fillWidth: true
                    onActivated: index => {
                        if (index >= 0 && index < root.hotkeyBehaviorValues.length)
                            root.workbench.setHotkeyBehavior(root.hotkeyBehaviorValues[index])
                    }
                }
                Text {
                    objectName: root.theme.active ? ("refraHotkeyRecordingHint") : ""
                    visible: root.hotkeyRecording
                    text: "正在录制：按住 Ctrl、Alt、Shift 或 Win，再按另一个键；Esc 取消"
                    color: root.theme.amber
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    PrismButton {
                        objectName: root.theme.active ? ("refraHotkeyRecordButton") : ""
                        theme: root.theme
                        primary: root.hotkeyRecording
                        text: root.hotkeyRecording ? "按下组合键…" : "录制快捷键"
                        Layout.fillWidth: true
                        onClicked: {
                            root.appShell.setHotkeyRecording(true)
                            refraHotkeyField.forceActiveFocus()
                        }
                    }
                    PrismButton {
                        objectName: root.theme.active ? ("refraHotkeyDefaultButton") : ""
                        theme: root.theme
                        text: "恢复默认"
                        Layout.fillWidth: true
                        onClicked: {
                            root.appShell.setHotkeyRecording(false)
                            root.workbench.setHotkey("Ctrl+Alt+T")
                        }
                    }
                }
            }
        }
        onOpened: {
            if (root.hotkeyRecording)
                Qt.callLater(function() { refraHotkeyField.forceActiveFocus() })
        }
        onClosed: root.appShell.setHotkeyRecording(false)
    }

    Item {
        id: homeCanvas
        objectName: root.theme.active ? "refraDarkHome" : ""
        anchors.fill: parent

        PrismHomeBackdrop {
            anchors.fill: parent
            dark: root.theme.refraDark
            // Align the light with a point inside the painted prism (1846 × 852).
            prismTipX: refraHeroArt.x + (refraHeroArt.width - refraHeroArt.paintedWidth) / 2
                       + refraHeroArt.paintedWidth * 0.53
            prismTipY: refraHeroArt.y + (refraHeroArt.height - refraHeroArt.paintedHeight) / 2
                       + refraHeroArt.paintedHeight * 0.635
            startTopY: homeStartActionSlot.y
        }

        Text {
            objectName: root.theme.active ? "refraDarkHomeBrand" : ""
            x: homeCanvas.width * 0.024
            y: homeCanvas.height * 0.03
            text: root.theme.refraLight
                  ? "<font color='#075bff'>Refra</font>Translator"
                  : "<font color='#00d9ff'>Refra</font>Translator"
            textFormat: Text.RichText
            color: root.theme.text
            font.family: "Arial Black"
            font.pixelSize: Math.max(24, Math.round(33 * root.artScale))
            font.weight: Font.Black
            font.letterSpacing: -0.7
        }

        Item {
            objectName: root.theme.active ? "refraDarkNavigationMenu" : ""
            anchors.fill: parent

            Repeater {
                id: p3NavigationSlotsRepeater
                model: root.navigationPages
                Item {
                    objectName: root.theme.active ? "refraDarkNavigationSlot" + index : ""
                    required property int index
                    x: homeCanvas.width * root.p3MenuOffsetFractions[index]
                    y: homeCanvas.height * (0.094 + index * 0.073)
                    width: homeCanvas.width * (index === 7 ? 0.48 : 0.51)
                    height: homeCanvas.height * 0.071
                }
            }
        }

        Image {
            id: refraHeroArt
            objectName: root.theme.active ? "refraDarkHeroImage" : ""
            x: homeCanvas.width * 0.537
            y: homeCanvas.height * 0.079
            width: homeCanvas.width * 0.437
            height: Math.min(homeCanvas.height * 0.34, width * 852 / 1846)
            source: "../assets/refra-hero-dark.png"
            fillMode: Image.PreserveAspectFit
            smooth: true
        }

        PrismHomeProfilePicker {
            x: summary.x
            y: homeCanvas.height * 0.812 - height / 2
            width: Math.min(implicitWidth, homeCanvas.width * 0.46)
            height: implicitHeight
            scaleFactor: root.artScale
            controller: root.workbench
            theme: root.theme
            onCreateRequested: createProfileDialog.open()
            onDeleteRequested: (profileId, profileName) => {
                deleteProfileDialog.profileId = profileId
                deleteProfileDialog.profileName = profileName
                deleteProfileDialog.open()
            }
        }

        Item {
            id: homeStartActionSlot
            objectName: root.theme.active ? "refraDarkStartActionSlot" : ""
            x: homeCanvas.width * 0.635
            y: homeCanvas.height * 0.673
            width: homeCanvas.width * 0.338
            height: homeCanvas.height * 0.12
        }

        RowLayout {
            id: summary
            objectName: root.theme.active ? "refraDarkHomeSummary" : ""
            x: homeCanvas.width * 0.039
            y: homeCanvas.height * 0.919 - height / 2
            width: Math.max(0, homeApplyActionSlot.x - x - spacing * 2)
            height: implicitHeight
            spacing: Math.max(10, Math.round(26 * root.artScale))

            Text {
                objectName: root.theme.active ? "refraDarkOcrStatus" : ""
                text: "OCR " + (root.workbench.ocrDevice || root.workbench.ocrStatus)
                      + " · " + root.workbench.detectionMaxSide + " px"
                color: root.theme.text
                font.family: root.theme.uiCjkFont
                font.pixelSize: root.summaryFontSize
                elide: Text.ElideRight
                Layout.alignment: Qt.AlignBaseline
                Layout.maximumWidth: summary.width * 0.27
                ToolTip.visible: ocrHover.hovered
                ToolTip.text: root.workbench.ocrStatus + " · " + root.workbench.detectionQualitySummary
                HoverHandler { id: ocrHover }
            }

            Text {
                text: "|"
                color: root.theme.textSoft
                font.family: root.theme.uiCjkFont
                font.pixelSize: root.summaryFontSize
                Layout.alignment: Qt.AlignBaseline
            }

            Text {
                objectName: root.theme.active ? "refraDarkModelName" : ""
                text: (root.workbench.backend === "builtin"
                       ? root.workbench.builtinModel : root.workbench.model) || "未配置翻译模型"
                color: root.theme.text
                font.family: root.theme.uiCjkFont
                font.pixelSize: root.summaryFontSize
                elide: Text.ElideMiddle
                Layout.alignment: Qt.AlignBaseline
                Layout.minimumWidth: summary.width * 0.14
                Layout.maximumWidth: summary.width * 0.32
                ToolTip.visible: truncated && modelHover.hovered
                ToolTip.text: text
                HoverHandler { id: modelHover }
            }

            Text {
                text: "|"
                color: root.theme.textSoft
                font.family: root.theme.uiCjkFont
                font.pixelSize: root.summaryFontSize
                Layout.alignment: Qt.AlignBaseline
            }

            Text {
                objectName: root.theme.active ? "refraDarkLastRunMetrics" : ""
                text: root.workbench.lastRunAvailable
                      ? "上次运行 OCR " + root.workbench.lastRunOcrPeakText
                        + " / LLM " + root.workbench.lastRunLlmPeakText
                      : "上次运行 · 暂无结果"
                color: root.workbench.lastRunAvailable ? root.theme.text : root.theme.textSoft
                font.family: root.theme.uiCjkFont
                font.pixelSize: root.summaryFontSize
                elide: Text.ElideRight
                Layout.alignment: Qt.AlignBaseline
                Layout.fillWidth: true
                ToolTip.visible: runHover.hovered
                ToolTip.text: root.workbench.lastRunStatus
                HoverHandler { id: runHover }
            }
        }

        Item {
            id: homeApplyActionSlot
            objectName: root.theme.active ? "refraDarkApplyActionSlot" : ""
            x: homeCanvas.width - homeCanvas.width * 0.032 - width
            y: summary.y + (summary.height - height) / 2
            width: Math.max(106, root.summaryFontSize * 7)
            height: Math.max(34, root.summaryFontSize * 1.8)
        }

        RowLayout {
            anchors.left: summary.left
            anchors.right: homeApplyActionSlot.right
            anchors.top: summary.bottom
            anchors.topMargin: Math.max(4, Math.round(7 * root.artScale))
            spacing: 7

            Rectangle {
                Layout.preferredWidth: 5
                Layout.preferredHeight: 5
                radius: width / 2
                color: homeStatus.color
                visible: homeStatus.text !== ""
            }

            Text {
                id: homeStatus
                objectName: root.theme.active ? "refraDarkHomeStatusText" : ""
                text: root.workbench.statusText
                color: root.workbench.statusTone === "error" ? root.theme.danger
                     : root.workbench.statusTone === "warning" ? root.theme.amber
                     : root.workbench.statusTone === "success" ? root.theme.accentText
                     : root.theme.textSoft
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: Math.max(12, Math.round(15 * root.artScale))
                elide: Text.ElideRight
                Layout.fillWidth: true
                ToolTip.visible: truncated && statusHover.hovered
                ToolTip.text: text
                HoverHandler { id: statusHover }
            }

            Text {
                objectName: root.theme.active ? "refraDarkRunState" : ""
                visible: root.workbench.running || root.workbench.runPhase === "stopping"
                         || root.workbench.runPhase === "failed"
                text: root.workbench.runState
                color: root.workbench.runTone === "error" ? root.theme.danger
                     : root.workbench.runTone === "warning" ? root.theme.amber
                     : root.theme.accentText
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: homeStatus.font.pixelSize
                Layout.maximumWidth: homeCanvas.width * 0.28
                elide: Text.ElideRight
                ToolTip.visible: truncated && runStateHover.hovered
                ToolTip.text: text
                HoverHandler { id: runStateHover }
            }

            Text {
                objectName: root.theme.active ? "refraDarkHomeUnsavedStatus" : ""
                visible: root.workbench.settingsDirty
                text: "有未应用更改"
                color: root.theme.amber
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: homeStatus.font.pixelSize
            }
        }
    }
}
