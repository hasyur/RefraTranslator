pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Shapes

Button {
    id: root

    required property var controller
    required property var theme
    property real scaleFactor: 1
    signal createRequested()
    signal deleteRequested(string profileId, string profileName)

    readonly property real markScale: Math.max(0.66, Math.min(1.28, scaleFactor))
    readonly property color markColor: theme.refraLight ? theme.text : "#ffffff"
    readonly property color labelColor: theme.refraLight ? theme.accentText : "#bce9ff"
    readonly property color strokeColor: theme.refraLight ? theme.accentText : theme.accent
    readonly property bool deletionAvailable: controller.hasProfile && !controller.running
                                             && controller.runPhase !== "stopping"

    function singleLine(name: string): string {
        return name.replace(/[\r\n\u2028\u2029]+/g, " ")
    }

    objectName: theme.active ? "prismHomeProfileButton" : ""
    implicitWidth: profileName.x + Math.min(nameMetrics.advanceWidth + 5 * markScale, 350 * markScale)
                   + 128 * markScale
    implicitHeight: Math.max(40, 53 * markScale)
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    text: controller.currentProfileName
    Accessible.name: "当前配置：" + text
    Accessible.description: "打开游戏配置列表，可选择、删除或新建配置"

    onClicked: popup.open()
    onEnabledChanged: if (!enabled) popup.close()
    onVisibleChanged: if (!visible) popup.close()
    Keys.onReturnPressed: clicked()
    Keys.onEnterPressed: clicked()
    Keys.onDownPressed: popup.open()

    background: Item {}

    contentItem: Item {
        clip: true

        Text {
            id: profileLabel
            x: 3 * root.markScale
            anchors.baseline: profileName.baseline
            text: "PROFILE"
            color: root.labelColor
            font.family: root.theme.displayFont
            font.italic: true
            font.weight: Font.Bold
            font.pixelSize: Math.round(27 * root.markScale)
        }

        Text {
            id: profileSubtitle
            x: profileLabel.x + profileLabel.width + 6 * root.markScale
            anchors.baseline: profileName.baseline
            text: "配置"
            color: root.markColor
            font.family: root.theme.uiFontFor(text)
            font.italic: true
            font.pixelSize: Math.round(24 * root.markScale)
        }

        TextMetrics {
            id: nameMetrics
            text: profileName.text
            font: profileName.font
        }

        Text {
            id: profileName
            objectName: root.theme.active ? "prismHomeProfileName" : ""
            x: profileSubtitle.x + profileSubtitle.width + 19 * root.markScale
            y: (parent.height - height) / 2
            width: Math.max(0, Math.min(nameMetrics.advanceWidth + 5 * root.markScale,
                                        350 * root.markScale, parent.width - x - 128 * root.markScale))
            height: implicitHeight
            clip: true
            text: root.singleLine(root.text)
            textFormat: Text.PlainText
            color: root.markColor
            font.family: root.theme.displayFontFor(text)
            font.italic: true
            font.weight: Font.ExtraBold
            font.pixelSize: Math.round(44 * root.markScale)
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(18 * root.markScale)
            verticalAlignment: Text.AlignVCenter
        }

        Shape {
            id: profileArrow
            x: profileName.x + profileName.width + 10 * root.markScale
            y: (parent.height - height) / 2 + 4 * root.markScale
            width: 25 * root.markScale
            height: 16 * root.markScale
            rotation: popup.visible ? 180 : 0
            preferredRendererType: Shape.CurveRenderer

            ShapePath {
                strokeWidth: -1
                fillColor: root.hovered || root.activeFocus || popup.visible
                           ? root.strokeColor : root.markColor
                startX: 0
                startY: 0
                PathLine { x: profileArrow.width; y: 0 }
                PathLine { x: profileArrow.width / 2; y: profileArrow.height }
                PathLine { x: 0; y: 0 }
            }
        }

        Shape {
            id: profileRule
            x: profileArrow.x + profileArrow.width + 15 * root.markScale
            y: (parent.height - height) / 2 + 2 * root.markScale
            width: 74 * root.markScale
            height: 14 * root.markScale
            opacity: root.enabled ? 1 : 0.45
            preferredRendererType: Shape.CurveRenderer

            ShapePath {
                strokeWidth: -1
                fillColor: root.strokeColor
                startX: 0
                startY: profileRule.height - 2 * root.markScale
                PathLine { x: profileRule.width; y: 0 }
                PathLine { x: profileRule.width; y: root.markScale }
                PathLine { x: 0; y: profileRule.height }
            }
        }
    }

    component ProfileAction: Button {
        id: action
        property bool selected: false
        readonly property bool emphasized: hovered || activeFocus

        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        padding: 0
        leftPadding: 12
        rightPadding: 8
        Keys.onReturnPressed: clicked()
        Keys.onEnterPressed: clicked()

        background: Rectangle {
            color: action.down || action.emphasized ? root.theme.actionSurface
                   : action.selected ? root.theme.glass : "transparent"
            border.width: action.visualFocus ? 1 : 0
            border.color: root.theme.accentText
        }

        contentItem: Text {
            text: root.singleLine(action.text)
            textFormat: Text.PlainText
            color: root.theme.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 14
            font.weight: action.selected ? Font.Bold : Font.DemiBold
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }

    Popup {
        id: popup
        objectName: root.theme.active ? "prismHomeProfilePopup" : ""
        readonly property Item overlay: root.Overlay.overlay
        readonly property int rowHeight: 42

        function focusProfile(index: int): void {
            if (index < 0 || index >= profileList.count) {
                addProfile.forceActiveFocus()
                return
            }
            profileList.currentIndex = index
            profileList.positionViewAtIndex(index, ListView.Contain)
            const row = profileList.currentItem as ProfileRow
            if (row)
                row.chooseAction.forceActiveFocus()
        }

        function moveFocus(step: int): void {
            if (addProfile.activeFocus) {
                if (step < 0)
                    focusProfile(profileList.count - 1)
                return
            }
            focusProfile(Math.max(0, profileList.currentIndex + step))
        }

        parent: root
        width: Math.min(306, overlay ? Math.max(0, overlay.width - 2 * margins) : 306)
        height: contentItem.implicitHeight + 2 * padding
        y: -height - 8
        padding: 5
        margins: 12
        modal: true
        dim: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onAboutToShow: root.controller.refreshProfiles()
        onOpened: focusProfile(Math.max(0, root.controller.currentProfileIndex))
        onClosed: if (root.enabled && root.visible) root.forceActiveFocus()

        background: Rectangle {
            color: root.theme.panel
            border.color: root.theme.lineStrong
        }

        contentItem: Column {
            Keys.onUpPressed: popup.moveFocus(-1)
            Keys.onDownPressed: popup.moveFocus(1)

            ListView {
                id: profileList
                objectName: root.theme.active ? "prismHomeProfileList" : ""
                readonly property int heightBudget: popup.overlay
                    ? popup.overlay.height - 2 * (popup.margins + popup.padding) - addProfile.height - 1
                    : 4 * popup.rowHeight
                width: parent.width
                height: Math.max(0, Math.min(Math.max(1, Math.min(count, 4)) * popup.rowHeight,
                                             heightBudget))
                clip: true
                keyNavigationEnabled: false
                boundsBehavior: Flickable.StopAtBounds
                model: root.controller.profileNames
                ScrollBar.vertical: ScrollBar {
                    width: 8
                    policy: ScrollBar.AsNeeded
                }

                delegate: ProfileRow {}

                component ProfileRow: Item {
                    id: row
                    required property int index
                    required property string modelData
                    readonly property alias chooseAction: chooseProfile
                    readonly property bool selected: index === root.controller.currentProfileIndex
                    readonly property string profileId: root.controller.profileIds[index] ?? ""

                    width: profileList.width - 10
                    height: popup.rowHeight

                    ProfileAction {
                        id: chooseProfile
                        objectName: root.theme.active ? "prismHomeChooseProfile_" + row.index : ""
                        anchors.left: parent.left
                        anchors.right: deleteProfile.left
                        height: parent.height
                        text: row.modelData
                        selected: row.selected
                        Accessible.name: "选择配置：" + text
                        Accessible.description: row.selected ? "当前配置" : "切换到此配置"
                        onActiveFocusChanged: if (activeFocus) row.scrollIntoView()
                        onClicked: {
                            if (!row.selected)
                                root.controller.selectProfile(row.index)
                            popup.close()
                        }

                        Rectangle {
                            visible: row.selected
                            width: 3
                            height: parent.height
                            color: root.theme.accentText
                        }
                    }

                    ProfileAction {
                        id: deleteProfile
                        objectName: root.theme.active ? "prismHomeDeleteProfile_" + row.index : ""
                        anchors.right: parent.right
                        height: parent.height
                        width: 42
                        padding: 0
                        leftPadding: 0
                        rightPadding: 0
                        enabled: root.deletionAvailable && row.profileId.length > 0
                        Accessible.name: "删除配置：" + row.modelData
                        onActiveFocusChanged: if (activeFocus) row.scrollIntoView()
                        onClicked: {
                            const profileId = row.profileId
                            const profileName = row.modelData
                            popup.close()
                            root.deleteRequested(profileId, profileName)
                        }

                        contentItem: Item {
                            Shape {
                                anchors.centerIn: parent
                                width: 16
                                height: 16
                                preferredRendererType: Shape.CurveRenderer
                                ShapePath {
                                    strokeColor: !deleteProfile.enabled ? root.theme.textDim
                                        : deleteProfile.emphasized ? root.theme.danger : root.theme.textSoft
                                    strokeWidth: 1.4
                                    fillColor: "transparent"
                                    startX: 1
                                    startY: 4
                                    PathLine { x: 15; y: 4 }
                                    PathMove { x: 5; y: 2 }
                                    PathLine { x: 11; y: 2 }
                                    PathMove { x: 3; y: 4 }
                                    PathLine { x: 4; y: 14 }
                                    PathLine { x: 12; y: 14 }
                                    PathLine { x: 13; y: 4 }
                                }
                            }
                        }
                    }

                    function scrollIntoView(): void {
                        profileList.currentIndex = index
                        profileList.positionViewAtIndex(index, ListView.Contain)
                    }
                }

                Text {
                    anchors.fill: parent
                    visible: profileList.count === 0
                    text: "暂无配置"
                    color: root.theme.textSoft
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: 14
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }

            Rectangle {
                width: parent.width
                height: 1
                color: root.theme.line
            }

            ProfileAction {
                id: addProfile
                objectName: root.theme.active ? "prismHomeAddProfileButton" : ""
                width: parent.width
                height: popup.rowHeight
                text: "＋  新建配置"
                Accessible.name: "新建游戏配置"
                onClicked: {
                    popup.close()
                    root.createRequested()
                }
            }
        }
    }
}
