import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import "../components"

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    property bool skinPresented: false
    property bool startPreludePending: false
    property bool profilePickerOpen: false
    property string pendingMenuAction: ""
    property real menuProgress: 0
    property Item preferencesFocusReturn: null
    property bool preferencesKeyboardFocus: false
    readonly property bool homePageSelected: root.workbench.currentPage === "HOME"
    readonly property bool reducedMenuMotion: root.workbench.reducedMotion
    readonly property bool menuInteractive: root.skinPresented && root.homePageSelected
                                            && root.pendingMenuAction === ""
                                            && root.menuProgress === 0 && !menuAnimation.running
                                            && !refraPreferencesDialog.visible
    readonly property real menuAngle: 14
    readonly property real menuAngleRadians: menuAngle * Math.PI / 180
    readonly property string homeVariant: root.appShell.dohnaHomeVariant || "normal"
    readonly property bool compactOverview: height < 580
    signal liveToggleRequested()
    signal saveRequested()

    onSkinPresentedChanged: {
        if (!skinPresented) {
            menuAnimation.stop()
            pendingMenuAction = ""
            if (!refraPreferencesDialog.visible) {
                menuProgress = homePageSelected ? 0 : 1
                preferencesFocusReturn = null
            }
        } else if (homePageSelected && appShell.hotkeyRecording) {
            Qt.callLater(function() {
                if (root.skinPresented && root.homePageSelected && root.appShell.hotkeyRecording)
                    refraPreferencesDialog.open()
            })
        }
    }

    onHomePageSelectedChanged: {
        if (homePageSelected) {
            restoreMenus()
        } else {
            menuAnimation.stop()
            pendingMenuAction = ""
            menuProgress = 1
            preferencesFocusReturn = null
            refraPreferencesDialog.close()
        }
    }

    onReducedMenuMotionChanged: {
        if (reducedMenuMotion) {
            menuAnimation.stop()
            menuProgress = homePageSelected ? 0 : 1
            completeMenuAction()
        }
    }

    onMenuInteractiveChanged: {
        if (menuInteractive && preferencesFocusReturn)
            Qt.callLater(restorePreferencesFocus)
    }

    Component.onCompleted: menuProgress = homePageSelected ? 0 : 1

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

    PreferencesDialog {
        id: refraPreferencesDialog
        theme: root.theme
        workbench: root.workbench
        appShell: root.appShell

        onClosed: {
            if (!root.skinPresented)
                root.preferencesFocusReturn = null
            else if (!root.preferencesFocusReturn)
                root.preferencesFocusReturn = rightMenu.itemAt(rightMenu.count - 1)?.actionButton ?? null
            if (root.homePageSelected)
                root.restoreMenus()
            if (root.menuInteractive && root.preferencesFocusReturn)
                Qt.callLater(root.restorePreferencesFocus)
        }
    }

    function completeMenuAction() {
        const action = root.pendingMenuAction
        if (action === "")
            return
        if (action === "preferences") {
            refraPreferencesDialog.open()
        } else {
            root.workbench.setPage(action)
        }
        root.pendingMenuAction = ""
    }

    function requestMenuAction(action, source) {
        if (!root.menuInteractive)
            return
        if (action === "preferences") {
            root.preferencesFocusReturn = source
            root.preferencesKeyboardFocus = source.visualFocus
        }
        root.pendingMenuAction = action
        if (root.reducedMenuMotion) {
            root.completeMenuAction()
        } else {
            menuAnimation.to = 1
            menuAnimation.duration = 180
            menuAnimation.start()
        }
    }

    function restoreMenus() {
        menuAnimation.stop()
        if (!root.skinPresented || root.reducedMenuMotion || root.menuProgress === 0) {
            root.menuProgress = 0
        } else {
            menuAnimation.to = 0
            menuAnimation.duration = 220
            menuAnimation.start()
        }
    }

    function restorePreferencesFocus() {
        const button = root.preferencesFocusReturn
        if (root.menuInteractive && button) {
            const reason = root.preferencesKeyboardFocus ? Qt.TabFocusReason : Qt.MouseFocusReason
            button.forceActiveFocus(reason)
            // Popup can return focus itself before forceActiveFocus runs.
            if (button.activeFocus && button.focusReason !== reason)
                button.focusReason = reason
            root.preferencesFocusReturn = null
        }
    }

    NumberAnimation {
        id: menuAnimation
        target: root
        property: "menuProgress"
        easing.type: Easing.OutCubic
        onFinished: root.completeMenuAction()
    }

    function requestProfileDelete(profileId, profileName) {
        root.profilePickerOpen = false
        deleteProfileDialog.profileId = profileId
        deleteProfileDialog.profileName = profileName
        deleteProfileDialog.open()
    }

    Rectangle {
        anchors.fill: parent
        color: "#fffefa"
    }

    component MenuStrip: Item {
        id: strip

        readonly property alias actionButton: button
        required property string menuKey
        required property string label
        required property bool themeActive
        property bool selected: false
        property real hitTop: 0
        property real hitHeight: height
        property real leftTop: 0
        property real leftBottom: 0
        property real rightTop: width
        property real rightBottom: width
        signal activated(Item source)

        Item {
            objectName: strip.themeActive ? "dohnaHomeMenuArtwork_" + strip.menuKey : ""
            anchors.fill: parent

            Image {
                anchors.fill: parent
                source: "../assets/home/menu-" + strip.menuKey + ".png"
                visible: !activeArtwork.visible
                smooth: true
                mipmap: true
                antialiasing: true
            }

            Image {
                id: activeArtwork
                anchors.fill: parent
                source: "../assets/home/menu-" + strip.menuKey + "-active.png"
                visible: status === Image.Ready
                         && (strip.selected || button.hovered || button.pressed || button.visualFocus)
                smooth: true
                mipmap: true
                antialiasing: true
            }
        }

        Button {
            id: button
            objectName: strip.themeActive ? "dohnaHomeMenuButton_" + strip.menuKey : ""
            x: Math.min(strip.leftTop, strip.leftBottom)
            y: strip.hitTop
            width: Math.max(strip.rightTop, strip.rightBottom) - x
            height: strip.hitHeight
            text: strip.label
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            Accessible.name: strip.label
            Accessible.description: "打开" + strip.label
            containmentMask: QtObject {
                // The source art is a trapezoid within the rotated strip.
                function contains(point: point): bool {
                    const yRatio = point.y / button.height
                    const left = strip.leftTop + yRatio * (strip.leftBottom - strip.leftTop)
                    const right = strip.rightTop + yRatio * (strip.rightBottom - strip.rightTop)
                    const x = point.x + button.x
                    return yRatio >= 0 && yRatio < 1 && x >= left && x < right
                }
            }
            onClicked: strip.activated(button)
            Keys.onReturnPressed: event => { if (!event.isAutoRepeat) strip.activated(button) }
            Keys.onEnterPressed: event => { if (!event.isAutoRepeat) strip.activated(button) }
            background: Item { }
            contentItem: Item { }
        }

        Shape {
            anchors.fill: parent
            visible: button.visualFocus
            antialiasing: true
            ShapePath {
                fillColor: "transparent"
                strokeColor: "#20131e"
                strokeWidth: 2
                startX: strip.leftTop + 3
                startY: strip.hitTop + 3
                PathLine { x: strip.rightTop - 3; y: strip.hitTop + 3 }
                PathLine { x: strip.rightBottom - 3; y: strip.hitTop + strip.hitHeight - 3 }
                PathLine { x: strip.leftBottom + 3; y: strip.hitTop + strip.hitHeight - 3 }
                PathLine { x: strip.leftTop + 3; y: strip.hitTop + 3 }
            }
        }
    }

    Item {
        id: stage
        objectName: root.theme.active ? "dohnaHomeStage" : ""
        // Keep controls in design units while the canvas fills both window axes.
        scale: Math.min(root.width / homeArtwork.designWidth, root.height / homeArtwork.designHeight)
        width: scale > 0 ? root.width / scale : 0
        height: scale > 0 ? root.height / scale : 0
        transformOrigin: Item.TopLeft

        DohnaHomeArtwork {
            id: homeArtwork
            objectName: root.theme.active ? "dohnaHomeArtwork" : ""
            anchors.fill: parent
            scenePresented: root.skinPresented && root.visible
                            && root.workbench.currentPage === "HOME"
            motionEnabled: !root.workbench.reducedMotion
            variant: root.homeVariant
            artwork: root.appShell.dohnaArtwork
        }

        Item {
            objectName: root.theme.active ? "dohnaHomeLeftMenuGroup" : ""
            readonly property real travel: root.menuProgress * 560
            x: -86 - travel * Math.cos(root.menuAngleRadians)
            y: 55 - travel * Math.sin(root.menuAngleRadians)
            rotation: root.menuAngle
            transformOrigin: Item.TopLeft
            z: 10
            enabled: root.menuInteractive

            Repeater {
                model: [
                    { key: "capture", action: "CAPTURE", label: "画面捕获", rightTop: 531, rightBottom: 516, hitTop: 16 },
                    { key: "ocr", action: "OCR", label: "文字识别", rightTop: 529, rightBottom: 511, hitTop: 0 },
                    { key: "translation", action: "TRANSLATION", label: "译文设置", rightTop: 535, rightBottom: 517, hitTop: 0 },
                    { key: "overlay", action: "OVERLAY", label: "字幕叠加", rightTop: 541, rightBottom: 523, hitTop: 0 }
                ]
                delegate: MenuStrip {
                    required property int index
                    required property var modelData
                    menuKey: modelData.key
                    label: modelData.label
                    themeActive: root.theme.active
                    selected: modelData.action === root.pendingMenuAction
                    y: index * 53 - hitTop
                    width: 560
                    height: modelData.key === "capture" ? 68 : hitHeight
                    hitTop: modelData.hitTop
                    hitHeight: 50
                    rightTop: modelData.rightTop
                    rightBottom: modelData.rightBottom
                    onActivated: source => root.requestMenuAction(modelData.action, source)
                }
            }
        }

        Item {
            objectName: root.theme.active ? "dohnaHomeRightMenuGroup" : ""
            readonly property real travel: root.menuProgress * 475
            x: stage.width - 370 + travel * Math.cos(root.menuAngleRadians)
            y: stage.height - 382 + travel * Math.sin(root.menuAngleRadians)
            rotation: root.menuAngle
            transformOrigin: Item.TopLeft
            z: 10
            enabled: root.menuInteractive

            Repeater {
                id: rightMenu
                model: [
                    { key: "cache", action: "CACHE", label: "翻译缓存" },
                    { key: "settings", action: "SETTINGS", label: "高级设置" },
                    { key: "preferences", action: "preferences", label: "工作台偏好" }
                ]
                delegate: MenuStrip {
                    required property int index
                    required property var modelData
                    menuKey: modelData.key
                    label: modelData.label
                    themeActive: root.theme.active
                    selected: modelData.action === root.pendingMenuAction
                    y: index * 69
                    width: 475
                    height: 64
                    leftTop: 29 + index * 9
                    leftBottom: 6 + index * 9
                    onActivated: source => root.requestMenuAction(modelData.action, source)
                }
            }
        }

        Button {
            id: profileButton
            objectName: root.theme.active ? "dohnaHomeProfileButton" : ""
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.horizontalCenterOffset: 20
            anchors.bottom: bottomBar.top
            anchors.bottomMargin: 9
            width: 248
            height: 32
            padding: 0
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            Accessible.name: "当前配置：" + root.workbench.currentProfileName
            Accessible.description: "打开时刷新游戏配置列表，可选择、删除或新建配置"
            onClicked: {
                if (!root.profilePickerOpen)
                    root.workbench.refreshProfiles()
                root.profilePickerOpen = !root.profilePickerOpen
                if (root.profilePickerOpen)
                    profileOverlay.forceActiveFocus()
            }
            background: Item {
                Rectangle { anchors.fill: parent; color: "#fffefa" }
                Rectangle {
                    x: 76
                    y: 25
                    width: 172
                    height: 1
                    color: profileButton.activeFocus ? "#a70b59" : "#765b70"
                }
            }
            contentItem: Item {
                Text {
                    x: 0
                    y: 4
                    width: 76
                    height: 22
                    text: "当前配置"
                    color: "#634d60"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    verticalAlignment: Text.AlignVCenter
                }
                Text {
                    x: 76
                    y: 2
                    width: 146
                    height: 24
                    text: root.workbench.currentProfileName
                    color: "#201824"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                Shape {
                    x: 230
                    y: 12
                    width: 8
                    height: 6
                    rotation: root.profilePickerOpen ? 180 : 0
                    ShapePath {
                        strokeColor: "#201824"
                        strokeWidth: 1.5
                        fillColor: "transparent"
                        startX: 0
                        startY: 1
                        PathLine { x: 4; y: 5 }
                        PathLine { x: 8; y: 1 }
                    }
                }
            }
        }

        Item {
            id: profileOverlay
            objectName: root.theme.active ? "dohnaHomeProfileOverlay" : ""
            anchors.fill: parent
            visible: root.profilePickerOpen
            enabled: visible
            z: 30
            focus: visible
            Keys.onEscapePressed: event => {
                event.accepted = true
                root.profilePickerOpen = false
                profileButton.forceActiveFocus()
            }
            MouseArea {
                anchors.fill: parent
                onClicked: {
                    root.profilePickerOpen = false
                    profileButton.forceActiveFocus()
                }
            }
            Rectangle {
                id: profilePanel
                objectName: root.theme.active ? "dohnaHomeProfilePanel" : ""
                property int profileRowHeight: root.workbench.profileNames.length > 0
                                               ? Math.min(4, root.workbench.profileNames.length) * 44 : 44
                x: profileButton.x + 68
                y: Math.max(28, profileButton.y - height - 12)
                width: 238
                height: profileRowHeight + 44
                color: "#fffefa"
                border.color: "#201824"
                border.width: 1
                z: 1
                ListView {
                    id: profileList
                    objectName: root.theme.active ? "dohnaHomeProfileList" : ""
                    x: 4
                    y: 0
                    width: parent.width - 8
                    height: profilePanel.profileRowHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: root.workbench.profileNames
                    delegate: Item {
                        required property int index
                        required property string modelData
                        width: profileList.width
                        height: 44
                        Rectangle {
                            anchors.fill: parent
                            color: index === root.workbench.currentProfileIndex ? "#fbe6f0" : "transparent"
                        }
                        Rectangle {
                            visible: index === root.workbench.currentProfileIndex
                            x: 0
                            y: 0
                            width: 3
                            height: parent.height
                            color: "#d4146a"
                        }
                        Button {
                            id: chooseProfileButton
                            objectName: root.theme.active ? "dohnaHomeChooseProfile_" + index : ""
                            x: 0
                            y: 0
                            width: parent.width - 44
                            height: parent.height
                            text: modelData
                            Accessible.name: "选择配置：" + modelData
                            Accessible.description: index === root.workbench.currentProfileIndex
                                                    ? "当前配置"
                                                    : "切换到此配置"
                            hoverEnabled: true
                            background: Rectangle {
                                color: chooseProfileButton.pressed ? "#f6dbe8"
                                     : chooseProfileButton.hovered
                                       && index !== root.workbench.currentProfileIndex
                                       ? "#f8eef3" : "transparent"
                            }
                            contentItem: Text {
                                leftPadding: 13
                                rightPadding: 8
                                text: chooseProfileButton.text
                                color: "#201824"
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: index === root.workbench.currentProfileIndex ? 15 : 14
                                font.weight: index === root.workbench.currentProfileIndex ? Font.Bold : Font.Normal
                                verticalAlignment: Text.AlignVCenter
                                elide: Text.ElideRight
                            }
                            onClicked: {
                                const selectedProfileId = root.workbench.profileIds[index]
                                if (selectedProfileId !== root.workbench.currentProfileId)
                                    root.workbench.selectProfile(index)
                                root.profilePickerOpen = false
                                profileButton.forceActiveFocus()
                            }
                        }
                        Button {
                            id: deleteProfileButton
                            objectName: root.theme.active ? "dohnaHomeDeleteProfile_" + index : ""
                            x: parent.width - 44
                            y: 0
                            width: 44
                            height: parent.height
                            enabled: root.workbench.hasProfile && !root.workbench.running
                                     && root.workbench.runPhase !== "stopping"
                            Accessible.name: "删除配置：" + modelData
                            hoverEnabled: true
                            background: Rectangle {
                                color: deleteProfileButton.pressed ? "#f2cbdc"
                                     : deleteProfileButton.hovered ? "#f8e4ec" : "transparent"
                            }
                            contentItem: Item {
                                Rectangle {
                                    x: 15
                                    y: 20
                                    width: 14
                                    height: 1.5
                                    color: deleteProfileButton.enabled ? "#6f626d" : "#a9a0a7"
                                }
                                Rectangle {
                                    x: 18
                                    y: 22
                                    width: 8
                                    height: 10
                                    color: "transparent"
                                    border.width: 1.3
                                    border.color: deleteProfileButton.enabled ? "#6f626d" : "#a9a0a7"
                                }
                                Rectangle {
                                    x: 19
                                    y: 19
                                    width: 6
                                    height: 1.5
                                    color: deleteProfileButton.enabled ? "#6f626d" : "#a9a0a7"
                                }
                            }
                            onClicked: root.requestProfileDelete(
                                           root.workbench.profileIds[index], modelData
                                       )
                        }
                    }
                }
                Text {
                    x: 4
                    y: 0
                    width: parent.width - 8
                    height: 44
                    visible: root.workbench.profileNames.length === 0
                    text: "暂无配置"
                    color: "#695769"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 13
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                Button {
                    id: addProfileButton
                    objectName: root.theme.active ? "dohnaHomeAddProfileButton" : ""
                    x: 4
                    y: parent.height - 42
                    width: parent.width - 8
                    height: 42
                    text: "＋  新建配置"
                    Accessible.name: "新建游戏配置"
                    hoverEnabled: true
                    background: Rectangle {
                        color: addProfileButton.pressed ? "#f3dce7"
                             : addProfileButton.hovered ? "#f8eef3" : "transparent"
                        Rectangle {
                            anchors.top: parent.top
                            width: parent.width
                            height: 1
                            color: "#ded7dd"
                        }
                    }
                    contentItem: Text {
                        leftPadding: 12
                        text: addProfileButton.text
                        color: "#201824"
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        verticalAlignment: Text.AlignVCenter
                    }
                    onClicked: {
                        root.profilePickerOpen = false
                        createProfileDialog.open()
                    }
                }
            }
        }

        Rectangle {
            id: bottomBar
            objectName: root.theme.active ? "dohnaHomeBottomBar" : ""
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 65
            color: "#231927"
            z: 20
            Rectangle { x: 0; y: 0; width: parent.width; height: 1; color: "#453448" }
            Rectangle { x: 211; y: 17; width: 1; height: 32; color: "#735b70" }
            Rectangle { x: 510; y: 17; width: 1; height: 32; color: "#735b70" }
            Rectangle { x: 711; y: 17; width: 1; height: 32; color: "#735b70" }
            Text {
                x: 30; y: 10; width: 170; height: 18
                text: "文字识别"
                color: "#e8dce7"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
            Text {
                objectName: root.theme.active ? "dohnaHomeOcrStatus" : ""
                x: 30; y: 33; width: 170; height: 20
                text: root.workbench.ocrStatus
                color: "#fffefa"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 14
                font.weight: Font.Medium
                elide: Text.ElideRight
            }
            Text {
                x: 239; y: 10; width: 254; height: 18
                text: root.workbench.backend === "builtin" ? "内置本地模型" : "外部翻译模型"
                color: "#e8dce7"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
            Text {
                objectName: root.theme.active ? "dohnaHomeTranslationModel" : ""
                x: 239; y: 33; width: 254; height: 20
                text: root.workbench.backend === "builtin" ? root.workbench.builtinModel : root.workbench.model
                color: "#fffefa"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 14
                font.weight: Font.Medium
                elide: Text.ElideMiddle
            }
            Text {
                x: 539; y: 10; width: 150; height: 18
                text: "上次运行"
                color: "#e8dce7"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
            Text {
                objectName: root.theme.active ? "dohnaHomeLastRunStatus" : ""
                x: 539; y: 33; width: 150; height: 20
                text: root.workbench.lastRunAvailable ? root.workbench.lastRunStatus : "暂无结果"
                color: "#fffefa"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 14
                font.weight: Font.Medium
                elide: Text.ElideRight
            }
            Text {
                x: 739; y: 10; width: 160; height: 18
                text: "实时翻译"
                color: "#e8dce7"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
            Rectangle {
                x: 739; y: 39; width: 6; height: 6; radius: 3
                color: root.workbench.runTone === "error" ? root.theme.danger
                     : root.workbench.runTone === "warning" ? root.theme.amber
                     : root.workbench.running ? root.theme.accent : "#c890ad"
            }
            Text {
                objectName: root.theme.active ? "dohnaHomeRunState" : ""
                x: 753; y: 33; width: 145; height: 20
                text: root.workbench.runState
                color: "#fffefa"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 14
                font.weight: Font.Medium
                elide: Text.ElideRight
            }
            Text {
                objectName: root.theme.active ? "dohnaHomeDirtyStatus" : ""
                x: saveAllButton.x; y: 49; width: saveAllButton.width; height: 14
                visible: root.workbench.settingsDirty
                text: "● 有未应用更改"
                color: root.theme.amber
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 10
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
            }
            Button {
                id: saveAllButton
                objectName: root.theme.active && root.workbench.currentPage === "HOME"
                            ? "saveAllButton" : ""
                anchors.right: startLiveButton.left
                anchors.rightMargin: 10
                y: 15; width: 138; height: 33
                enabled: root.workbench.hasProfile
                text: "应用更改"
                Accessible.name: "保存并应用更改"
                hoverEnabled: true
                onClicked: root.saveRequested()
                background: Rectangle {
                    color: saveAllButton.pressed ? "#e9dce7"
                         : saveAllButton.hovered ? "#f0e7f0" : "#fffefa"
                    border.width: saveAllButton.activeFocus ? 2 : 0
                    border.color: "#d4146a"
                }
                contentItem: Text {
                    text: saveAllButton.text
                    color: "#201824"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
            Button {
                id: startLiveButton
                objectName: root.theme.active && root.workbench.currentPage === "HOME"
                            ? "startLiveButton" : ""
                anchors.right: parent.right
                anchors.rightMargin: 32
                y: 15; width: 180; height: 33
                enabled: root.workbench.runPhase !== "stopping"
                         && !root.startPreludePending
                         && (root.workbench.canStart || root.workbench.running)
                text: root.startPreludePending ? "正在点亮光路…" : root.workbench.startButtonText
                Accessible.name: text
                hoverEnabled: true
                onClicked: root.liveToggleRequested()
                background: Rectangle {
                    color: startLiveButton.pressed ? "#432b48"
                         : startLiveButton.hovered ? "#704e78" : "#604066"
                    border.width: startLiveButton.activeFocus ? 2 : 0
                    border.color: "#fffefa"
                }
                contentItem: Text {
                    text: startLiveButton.text
                    color: "#fffefa"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
            }
            Text {
                objectName: root.theme.active ? "dohnaHomeModelStatus" : ""
                x: startLiveButton.x; y: 49; width: startLiveButton.width; height: 14
                visible: root.workbench.backend === "builtin" && !root.workbench.localModelReady
                text: root.workbench.localModelStatus
                color: root.theme.amber
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 10
                horizontalAlignment: Text.AlignRight
                elide: Text.ElideRight
            }
        }

        HoverHandler {
            id: artworkPointerHandler
            blocking: false
            acceptedDevices: PointerDevice.Mouse
            enabled: homeArtwork.scenePresented && homeArtwork.motionEnabled
            onPointChanged: {
                const artPoint = homeArtwork.mapFromItem(stage, point.position)
                homeArtwork.updatePointer(artPoint)
            }
            onHoveredChanged: {
                if (!hovered)
                    homeArtwork.resetPointer()
            }
        }
    }

}
