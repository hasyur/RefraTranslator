pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"
import "pages"

Item {
    id: root
    required property var appShell
    readonly property bool skinPresented: appShell.visible && appShell.activeSkin === root
    readonly property bool fullCanvasHome: boundWorkbench.currentPage === "HOME"
    readonly property real minimumWorkbenchWidth: 980
    objectName: dohnaTheme.active ? "dohnaWorkbenchView" : ""

    // The sole context property is intentionally injected by QmlWorkbenchHost.
    // qmllint disable unqualified
    readonly property var boundWorkbench: workbench
    // qmllint enable unqualified

    readonly property var pages: [
        { key: "HOME", label: "总览" },
        { key: "CAPTURE", label: "画面捕获", title: "CAPTURE", art: "marisa",
          paper: "#ff388e", print: "#eb2379", size: 1.10, left: -0.105, top: 0.323 },
        { key: "OCR", label: "文字识别", title: "OCR", art: "cirno",
          paper: "#9bcff5", print: "#75b4e3", size: 0.93, left: -0.053, top: 0.290 },
        { key: "TRANSLATION", label: "译文设置", title: "TRANSLATE", art: "yukari",
          paper: "#d5affb", print: "#bb91df", size: 0.89, left: -0.018, top: 0.302 },
        { key: "OVERLAY", label: "字幕叠加", title: "OVERLAY", art: "reimu",
          paper: "#ffbd59", print: "#e99f40", size: 1.04, left: -0.075, top: 0.312 },
        { key: "CACHE", label: "翻译缓存", title: "CACHE", art: "remilia",
          paper: "#faa2ab", print: "#eb889b", size: 0.86, left: -0.012, top: 0.296 },
        { key: "SETTINGS", label: "高级设置", title: "SETTINGS", art: "sakuya",
          paper: "#a3efdc", print: "#79daca", size: 0.84, left: -0.030, top: 0.309 }
    ]
    readonly property int visualPageIndex: Math.max(0, pages.findIndex(
        page => page.key === boundWorkbench.currentPage))
    readonly property string visualPage: boundWorkbench.currentPage
    readonly property bool compactWidth: width <= 1150
    readonly property bool compactHeight: height <= 740
    readonly property real barInset: Math.round(Math.max(16, Math.min(32, width * 0.02)))
    readonly property real posterWidth: Math.round(Math.max(215, Math.min(510, width * 0.70 - 445)))
    readonly property real contentInset: compactWidth ? 22 : Math.round(Math.min(48, width * 0.032))
    readonly property real contentVerticalInset: compactHeight ? 16
        : Math.round(Math.min(35, height * 0.036))
    readonly property bool animationsRunning: skinPresented && !boundWorkbench.reducedMotion
    readonly property bool pageContentReady: true
    readonly property bool pageMotionEnabled: animationsRunning && pageContentReady
    readonly property bool reduceMotion: boundWorkbench.reducedMotion
    readonly property bool pageTransitioning: animationsRunning && pageTransition.running
    property int pageTransitionSequence: 0
    readonly property bool startPreludePending: appShell.startPreludePending
    readonly property int startPreludeMotion: dohnaTheme.startPreludeMotion

    function showError(title, message) {
        errorDialog.errorTitle = title
        errorDialog.errorMessage = message
        pulseVisualWarning()
        errorDialog.open()
    }

    function pulseVisualAction(action) {
        feedback.pulseAction(action)
    }

    function pulseVisualWarning() {
        feedback.pulseWarning()
    }

    function pulseVisualStart() {
        feedback.pulseStart()
    }

    function settlePageTransition() {
        pageTransition.stop()
        pageContentTranslate.x = 0
        pageHeaderTranslate.x = 0
    }

    function beginPageTransition() {
        settlePageTransition()
        pageTransitionSequence += 1
        if (!animationsRunning || visualPage === "HOME")
            return
        pageContentTranslate.x = compactWidth ? 18 : 28
        pageHeaderTranslate.x = compactWidth ? -10 : -16
        pageTransition.start()
    }

    onVisualPageChanged: beginPageTransition()

    onReduceMotionChanged: {
        if (reduceMotion) {
            settlePageTransition()
            feedback.settle()
            if (startPreludePending)
                appShell.completeStartPrelude()
        }
    }

    onSkinPresentedChanged: {
        if (!skinPresented)
            settlePageTransition()
    }

    DohnaTheme {
        id: dohnaTheme
        objectName: active ? "dohnaTheme" : ""
        active: root.appShell.activeSkin === root
        reducedMotion: root.reduceMotion
    }

    Rectangle {
        objectName: dohnaTheme.active ? "skinBackground" : ""
        anchors.fill: parent
        color: root.fullCanvasHome ? dohnaTheme.paper : dohnaTheme.innerPaper
        z: -1
    }

    Item {
        id: header
        objectName: dohnaTheme.active ? "pageHeaderBar" : ""
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: root.fullCanvasHome ? 0 : root.compactHeight ? 56 : 68
        visible: !root.fullCanvasHome

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: root.barInset
            anchors.rightMargin: root.compactWidth ? root.barInset : Math.round(root.width * 0.03)
            anchors.bottomMargin: 2
            spacing: root.compactWidth ? 12 : 24

            Image {
                objectName: dohnaTheme.active ? "refraBrandWordmark" : ""
                Layout.preferredWidth: root.compactWidth ? 92 : 120
                Layout.preferredHeight: root.compactWidth ? 40 : 50
                source: "assets/home/wordmark.png"
                fillMode: Image.PreserveAspectFit
                mipmap: true
                Accessible.role: Accessible.Graphic
                Accessible.name: "Refra Translator"
            }

            Rectangle {
                Layout.preferredWidth: 1
                Layout.preferredHeight: root.compactWidth ? 36 : 34
                color: dohnaTheme.innerRule
            }

            RowLayout {
                Layout.leftMargin: root.compactWidth ? 0 : -4
                spacing: root.compactWidth ? 2 : 4

                Repeater {
                    model: root.pages

                    DohnaShellButton {
                        required property int index
                        required property var modelData
                        objectName: dohnaTheme.active ? "navigationButton" + index : ""
                        theme: dohnaTheme
                        Layout.preferredWidth: root.compactWidth ? (index === 0 ? 46 : 81)
                            : (index === 0 ? 73 : 101)
                        Layout.preferredHeight: root.compactHeight ? 42 : 45
                        navigation: true
                        selected: root.visualPageIndex === index
                        text: modelData.label
                        onClicked: root.boundWorkbench.setPage(modelData.key)
                    }
                }
            }

            Item { Layout.fillWidth: true }

            RowLayout {
                objectName: dohnaTheme.active ? "activeProfileCard" : ""
                Layout.fillWidth: false
                Layout.minimumWidth: root.compactWidth ? 112 : 150
                Layout.maximumWidth: root.compactWidth ? 210 : 260
                Layout.preferredWidth: root.compactWidth ? profileName.implicitWidth : 161
                spacing: 20

                Rectangle {
                    visible: !root.compactWidth
                    Layout.preferredHeight: 25
                    Layout.preferredWidth: 1
                    color: dohnaTheme.innerRule
                }
                Text {
                    visible: !root.compactWidth
                    text: "当前配置"
                    color: dohnaTheme.innerMuted
                    font.family: dohnaTheme.innerUiFont
                    font.pixelSize: 13
                }
                Text {
                    id: profileName
                    objectName: dohnaTheme.active ? "activeProfileName" : ""
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    text: root.boundWorkbench.currentProfileName
                    textFormat: Text.PlainText
                    color: dohnaTheme.innerInk
                    font.family: dohnaTheme.innerUiFont
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    elide: Text.ElideRight
                }
            }
        }

        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 2
            color: dohnaTheme.innerInk
        }
    }

    Item {
        id: body
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: header.bottom
        anchors.bottom: footer.top
        clip: !root.fullCanvasHome

        Item {
            objectName: dohnaTheme.active ? "dohnaBackdrop" : ""
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: root.posterWidth + 12
            visible: !root.fullCanvasHome
            clip: true

            DohnaPagePoster {
                objectName: dohnaTheme.active ? "dohnaPagePoster" : ""
                anchors.fill: parent
                anchors.rightMargin: 12
                theme: dohnaTheme
                artwork: root.appShell.dohnaArtwork
                page: root.pages[Math.max(1, root.visualPageIndex)]
                compact: root.compactWidth || root.compactHeight
                titleTransform: Translate {
                    id: pageHeaderTranslate
                    objectName: dohnaTheme.active ? "pageHeaderTranslate" : ""
                }
            }
        }

        Item {
            anchors.fill: parent
            anchors.leftMargin: root.fullCanvasHome ? 0 : root.posterWidth
            clip: !root.fullCanvasHome

            Item {
                id: pageMotion
                objectName: dohnaTheme.active ? "pageContentMotion" : ""
                anchors.fill: parent
                transform: Translate {
                    id: pageContentTranslate
                    objectName: dohnaTheme.active ? "pageContentTranslate" : ""
                }

                StackLayout {
                    objectName: dohnaTheme.active ? "pageStack" : ""
                    anchors.fill: parent
                    anchors.leftMargin: root.fullCanvasHome ? 0 : root.contentInset
                    anchors.rightMargin: anchors.leftMargin
                    anchors.topMargin: root.fullCanvasHome ? 0 : root.contentVerticalInset
                    anchors.bottomMargin: anchors.topMargin
                    currentIndex: root.visualPageIndex

                    HomePage {
                        objectName: dohnaTheme.active ? "homePage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        skinPresented: root.skinPresented
                        startPreludePending: root.startPreludePending
                        onLiveToggleRequested: root.appShell.requestLiveToggle()
                        onSaveRequested: root.appShell.saveAll()
                    }
                    DohnaCapturePage {
                        objectName: dohnaTheme.active ? "capturePage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        transitionSerial: root.pageTransitionSequence
                        pageMotionEnabled: root.pageMotionEnabled
                        onVisualAction: action => root.pulseVisualAction(action)
                    }
                    DohnaOcrPage {
                        objectName: dohnaTheme.active ? "ocrPage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        transitionSerial: root.pageTransitionSequence
                        pageMotionEnabled: root.pageMotionEnabled
                        onVisualAction: action => root.pulseVisualAction(action)
                    }
                    DohnaTranslationPage {
                        objectName: dohnaTheme.active ? "translationPage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        transitionSerial: root.pageTransitionSequence
                        pageMotionEnabled: root.pageMotionEnabled
                        onVisualAction: action => root.pulseVisualAction(action)
                    }
                    DohnaOverlayPage {
                        objectName: dohnaTheme.active ? "overlayPage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        workbenchDialogVisible: errorDialog.visible
                        transitionSerial: root.pageTransitionSequence
                        pageMotionEnabled: root.pageMotionEnabled
                        onVisualAction: action => root.pulseVisualAction(action)
                    }
                    CachePage {
                        objectName: dohnaTheme.active ? "cachePage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        transitionSerial: root.pageTransitionSequence
                        pageMotionEnabled: root.pageMotionEnabled
                        onVisualAction: action => root.pulseVisualAction(action)
                    }
                    SettingsPage {
                        objectName: dohnaTheme.active ? "settingsPage" : ""
                        theme: dohnaTheme
                        appShell: root.appShell
                        workbench: root.boundWorkbench
                        transitionSerial: root.pageTransitionSequence
                        pageMotionEnabled: root.pageMotionEnabled
                        onVisualAction: action => root.pulseVisualAction(action)
                    }
                }
            }
        }
    }

    DohnaInnerFooter {
        id: footer
        objectName: dohnaTheme.active ? "dohnaInnerFooter" : ""
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: root.fullCanvasHome ? 0 : root.compactHeight ? 62 : 93
        visible: !root.fullCanvasHome
        theme: dohnaTheme
        workbench: root.boundWorkbench
        inset: root.compactHeight ? root.barInset : Math.max(root.barInset, Math.round(root.width * 0.03))
        compact: root.compactHeight
        startPreludePending: root.startPreludePending
        onSaveRequested: root.appShell.saveAll()
        onLiveToggleRequested: root.appShell.requestLiveToggle()
    }

    DohnaFeedbackLayer {
        id: feedback
        objectName: dohnaTheme.active ? "dohnaFeedbackLayer" : ""
        anchors.fill: parent
        theme: dohnaTheme
        reducedMotion: root.reduceMotion
        motionEnabled: root.animationsRunning
    }

    PrismDialog {
        id: errorDialog
        objectName: dohnaTheme.active ? "errorDialog" : ""
        surfaceName: "errorDialog"
        theme: dohnaTheme
        parent: Overlay.overlay
        anchors.centerIn: parent
        property string errorTitle: "操作失败"
        property string errorMessage: ""
        title: errorTitle
        acceptText: "确认"
        showRejectButton: false
        acceptTone: "danger"
        width: Math.min(480, root.width - 80)

        Text {
            text: errorDialog.errorMessage
            color: dohnaTheme.text
            font.family: dohnaTheme.uiFontFor(text)
            font.pixelSize: 15
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
    }

    ParallelAnimation {
        id: pageTransition

        NumberAnimation {
            target: pageContentTranslate
            property: "x"
            to: 0
            duration: dohnaTheme.dohnaPageMotion
            easing.type: Easing.OutCubic
        }

        NumberAnimation {
            target: pageHeaderTranslate
            property: "x"
            to: 0
            duration: dohnaTheme.dohnaTitleMotion
            easing.type: Easing.OutCubic
        }
    }
}
