import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    required property var workbench
    required property var appShell
    readonly property string sideMode: appShell.translationSideMode
    readonly property bool prism: !theme.dohna
    readonly property int resultCount: workbench.lastRunTranslationResults.length
    readonly property bool showResults: workbench.lastRunAvailable && (!prism || resultCount > 0)

    function selectBackend(index) {
        root.workbench.setBackend(index === 0 ? "builtin" : "external")
        root.visualAction("trace")
    }
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    signal visualAction(string action)
    property alias settingsScroll: translationFormScroll

    component TranslationTab: Button {
        id: tab
        required property string mode
        readonly property bool selected: root.sideMode === mode
        objectName: root.theme.active && root.prism ? "translationTab-" + mode : ""
        text: mode === "settings" ? "翻译设置" : "术语表"
        padding: 0
        implicitWidth: contentItem.implicitWidth
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        Layout.fillHeight: true
        onClicked: root.appShell.setTranslationSideMode(mode)

        contentItem: Text {
            text: tab.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 20
            font.weight: Font.Bold
            color: tab.selected ? root.theme.text : root.theme.textSoft
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            color: "transparent"
            border.width: tab.visualFocus ? 1 : 0
            border.color: root.theme.accent

            Rectangle {
                visible: tab.selected || tab.hovered
                anchors.bottom: parent.bottom
                width: parent.width
                height: 2
                color: root.theme.accentText
            }
        }
    }

    PrismDialog {
        id: deleteModelDialog
        objectName: root.theme.active ? ("deleteModelDialog") : ""
        surfaceName: "deleteModelDialog"
        theme: root.theme
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "确认删除内置模型"
        acceptText: "删除模型"
        rejectText: "取消"
        acceptTone: "danger"
        width: Math.min(480, root.width - 40)

        Text {
            text: "将删除当前选择的模型文件并释放磁盘空间。运行时文件不会被删除。\n\n模型：" + root.workbench.builtinModel
            color: root.theme.text
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 15
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        onAccepted: root.workbench.deleteBuiltinModel(true)
    }

    RowLayout {
        anchors.fill: parent
        spacing: root.prism ? 0 : 16

        PrismPanel {
            objectName: root.theme.active ? ("translationPrimaryPanel") : ""
            theme: root.theme
            motionRole: "primary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: root.prism ? 328 : 360

            ColumnLayout {
                anchors.fill: parent
                spacing: root.prism ? 18 : 16

                SectionHeader {
                    theme: root.theme
                    title: root.prism ? "原文与译文" : "翻译流"
                    englishTitle: root.prism ? "TEXT" : ""
                    meta: root.prism ? "上次运行" : (root.workbench.backend === "builtin" ? "LOCAL" : "EXTERNAL")
                    Layout.fillWidth: true
                }

                UnavailableState {
                    objectName: root.theme.active && !root.prism ? "translationLastRunUnavailable" : ""
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !root.prism && !root.workbench.lastRunAvailable
                    eyebrow: "LAST RUN TRANSLATION · UNAVAILABLE"
                    title: "尚无上次运行结果"
                    detail: root.workbench.lastRunStatus
                }

                Shared.ReadingEmptyState {
                    objectName: root.theme.active && root.prism ? "translationLastRunUnavailable" : ""
                    visible: root.prism && !root.showResults
                    theme: root.theme
                    title: "尚无翻译结果"
                    detail: root.workbench.hasProfile
                            ? "运行并结束一次翻译后，可在这里查看原文和译文。"
                            : root.workbench.lastRunStatus
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                }

                Flickable {
                    id: resultsList
                    objectName: root.theme.active ? "translationLastRunList" : ""
                    visible: root.showResults
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    contentWidth: width
                    contentHeight: translationLastRunColumn.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: Shared.PrismScrollBar { id: resultsBar; theme: root.theme }

                    ColumnLayout {
                        id: translationLastRunColumn
                        width: resultsList.width - (root.prism && resultsBar.visible ? resultsBar.contentInset : 0)
                        spacing: root.prism ? 0 : 8
                        Text {
                            text: root.prism
                                  ? root.workbench.lastRunStatus + " · " + root.resultCount + " 条译文"
                                  : root.workbench.lastRunStatus
                            color: root.prism ? root.theme.textSoft : root.theme.accentText
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: root.prism ? 13 : 12
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.leftMargin: root.prism ? 6 : 0
                            Layout.rightMargin: root.prism ? 6 : 0
                            Layout.topMargin: root.prism ? 12 : 0
                        }
                        Repeater {
                            model: root.workbench.lastRunTranslationResults
                            Rectangle {
                                id: result
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.leftMargin: root.prism ? 6 : 0
                                Layout.rightMargin: root.prism ? 6 : 0
                                implicitHeight: root.prism ? Math.max(125, resultContent.implicitHeight + 44)
                                                           : Math.max(76, translationText.implicitHeight + 26)
                                color: "transparent"
                                border.color: root.theme.line
                                border.width: root.prism ? 0 : 1

                                Rectangle {
                                    visible: root.prism
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    height: 1
                                    color: root.theme.line
                                }

                                ColumnLayout {
                                    id: resultContent
                                    anchors.fill: parent
                                    anchors.leftMargin: root.prism ? 0 : 10
                                    anchors.rightMargin: root.prism ? 0 : 10
                                    anchors.topMargin: root.prism ? 26 : 10
                                    anchors.bottomMargin: root.prism ? 20 : 10
                                    spacing: root.prism ? 11 : 3
                                    Text {
                                        text: result.modelData.sourceText
                                        color: root.prism ? root.theme.textSoft : root.theme.textDim
                                        font.family: root.theme.uiFontFor(text)
                                        font.pixelSize: root.prism ? 15 : 14
                                        wrapMode: root.prism ? Text.Wrap : Text.NoWrap
                                        elide: root.prism ? Text.ElideNone : Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Text {
                                        id: translationText
                                        text: result.modelData.translatedText
                                        color: root.theme.text
                                        font.family: root.theme.uiFontFor(text)
                                        font.pixelSize: root.prism ? 25 : 16
                                        font.weight: root.prism ? Font.Bold : Font.Normal
                                        wrapMode: root.prism ? Text.Wrap : Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }
                    }
                }

                RowLayout {
                    visible: root.prism
                    Layout.fillWidth: true
                    Layout.leftMargin: 6
                    Layout.rightMargin: 6
                    spacing: 28
                    Text {
                        text: root.workbench.backend === "builtin" ? "内置本地模型" : "外部 API"
                        color: root.theme.text
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 14
                        font.weight: Font.Bold
                    }
                    Text {
                        text: root.workbench.backend === "builtin"
                              ? root.workbench.localModelStatus : root.workbench.connectionState
                        color: root.theme.textSoft
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                    }
                }

                Rectangle {
                    visible: !root.prism
                    Layout.fillWidth: true
                    implicitHeight: 82
                    color: "transparent"
                    border.color: root.theme.line
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 13
                        spacing: 4
                        Text {
                            text: "连接状态"
                            color: root.theme.accentText
                            font.family: root.theme.monoFontFor(text)
                            font.pixelSize: 12
                            font.letterSpacing: 1
                        }
                        Text {
                            text: root.workbench.backend === "builtin"
                                  ? root.workbench.localModelStatus
                                  : root.workbench.connectionState
                            color: root.theme.textSoft
                            font.family: root.theme.uiFontFor(text)
                            font.pixelSize: 14
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                }
            }
        }

        PrismPanel {
            objectName: root.theme.active ? ("translationSecondaryPanel") : ""
            theme: root.theme
            raised: true
            motionRole: "secondary"
            transitionSerial: root.transitionSerial
            motionEnabled: root.pageMotionEnabled && root.visible
            Layout.fillWidth: true
            Layout.preferredWidth: root.prism ? 384 : 390
            Layout.maximumWidth: root.prism ? 384 : 390
            Layout.minimumWidth: 350
            Layout.fillHeight: true

            ColumnLayout {
                anchors.fill: parent
                spacing: root.prism ? 17 : 12

                Item {
                    visible: root.prism
                    Layout.fillWidth: true
                    Layout.preferredHeight: 58

                    RowLayout {
                        anchors.left: parent.left
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        spacing: 32

                        TranslationTab { mode: "settings" }
                        TranslationTab { mode: "glossary" }
                    }

                    Rectangle {
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: root.theme.line
                        z: -1
                    }
                }

                RowLayout {
                    visible: !root.prism
                    Layout.fillWidth: true
                    spacing: 7
                    PrismButton {
                        theme: root.theme
                        text: "翻译设置"
                        primary: root.sideMode === "settings"
                        Layout.fillWidth: true
                        onClicked: root.appShell.setTranslationSideMode("settings")
                    }
                    PrismButton {
                        theme: root.theme
                        text: "术语表"
                        primary: root.sideMode === "glossary"
                        Layout.fillWidth: true
                        onClicked: root.appShell.setTranslationSideMode("glossary")
                    }
                }

                StackLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    currentIndex: root.sideMode === "settings" ? 0 : 1

                    Flickable {
                        id: translationFormScroll
                        onContentYChanged: {
                            if (translationScrollSync.active && !translationScrollSync.restoring
                                    && root.workbench.currentPage === "TRANSLATION")
                                root.appShell.rememberScrollPosition(
                                    "TRANSLATION", "settingsForm", contentY
                                )
                        }
                        Shared.ScrollPositionSync {
                            id: translationScrollSync
                            appShell: root.appShell
                            flickable: translationFormScroll
                            pageKey: "TRANSLATION"
                            scrollKey: "settingsForm"
                            active: root.theme.active && root.visible
                                    && root.workbench.currentPage === "TRANSLATION"
                        }
                        contentWidth: width
                        contentHeight: settingsForm.implicitHeight
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: Shared.PrismScrollBar { id: translationBar; theme: root.theme }

                        Shared.FocusScrollGuard { flickable: translationFormScroll }

                        ColumnLayout {
                            id: settingsForm
                            width: parent.width - translationBar.contentInset
                            spacing: 12

                            Shared.ReadingFieldLabel {
                                visible: root.prism
                                theme: root.theme
                                title: "翻译后端"
                            }
                            SectionHeader {
                                visible: !root.prism
                                theme: root.theme
                                title: "翻译后端"
                                meta: root.workbench.backend.toUpperCase()
                                Layout.fillWidth: true
                            }

                            Shared.ReadingSegmentedControl {
                                visible: root.prism
                                theme: root.theme
                                firstText: "内置本地模型"
                                secondText: "外部 API"
                                firstObjectName: root.prism ? "translationTraceAction" : ""
                                firstDescription: "使用本机模型翻译。"
                                secondDescription: "使用外部 API 翻译。"
                                firstSettingKey: "translation-backend"
                                secondSettingKey: "translation-backend"
                                currentIndex: root.workbench.backend === "builtin" ? 0 : 1
                                enabled: !root.workbench.downloading
                                onActivated: index => root.selectBackend(index)
                            }

                            RowLayout {
                                visible: !root.prism
                                Layout.fillWidth: true
                                spacing: 8
                                PrismButton {
                                    objectName: root.theme.active && !root.prism ? "translationTraceAction" : ""
                                    theme: root.theme
                                    text: "内置本地模型"
                                    settingDescription: "选择使用本机模型或外部 API 翻译。"
                                    settingKey: "translation-backend"
                                    primary: root.workbench.backend === "builtin"
                                    enabled: !root.workbench.downloading
                                    Layout.fillWidth: true
                                    onClicked: root.selectBackend(0)
                                }
                                PrismButton {
                                    theme: root.theme
                                    text: "外部 API"
                                    settingDescription: "选择使用本机模型或外部 API 翻译。"
                                    settingKey: "translation-backend"
                                    primary: root.workbench.backend === "external"
                                    enabled: !root.workbench.downloading
                                    Layout.fillWidth: true
                                    onClicked: root.selectBackend(1)
                                }
                            }

                            ColumnLayout {
                                objectName: root.theme.active ? ("builtinSettings") : ""
                                visible: root.workbench.backend === "builtin"
                                Layout.fillWidth: true
                                spacing: 11

                                Shared.SettingLabel {
                                    theme: root.theme
                                    title: "内置模型"
                                    meta: "GGUF"
                                    description: "选择用于本地翻译的模型文件。"
                                    settingKey: "translation-builtin-model"
                                }
                                PrismComboBox {
                                    theme: root.theme
                                    accessibleName: "内置翻译模型"
                                    settingDescription: "选择用于本地翻译的模型文件。"
                                    settingKey: "translation-builtin-model"
                                    model: root.workbench.builtinModelNames
                                    currentIndex: Math.max(0, root.workbench.builtinModelIds.indexOf(root.workbench.builtinModel))
                                    enabled: !root.workbench.downloading
                                    Layout.fillWidth: true
                                    onActivated: index => {
                                        if (index >= 0 && index < root.workbench.builtinModelIds.length)
                                            root.workbench.setBuiltinModel(root.workbench.builtinModelIds[index])
                                    }
                                }

                                Text {
                                    text: root.workbench.localModelStatus
                                    color: root.theme.textSoft
                                    font.family: root.theme.uiFontFor(text)
                                    font.pixelSize: 13
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }

                                ProgressBar {
                                    visible: root.workbench.downloading || root.workbench.downloadProgress > 0
                                    from: 0
                                    to: 100
                                    value: root.workbench.downloadProgress
                                    Layout.fillWidth: true
                                    background: Rectangle { color: root.theme.line; implicitHeight: 4 }
                                    contentItem: Item {
                                        implicitHeight: 4
                                        Rectangle {
                                            width: parent.width * Math.max(0, Math.min(1, root.workbench.downloadProgress / 100))
                                            height: parent.height
                                            color: root.theme.accent
                                        }
                                    }
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    PrismButton {
                                        theme: root.theme
                                        text: root.workbench.modelInstallActionText
                                        primary: !root.workbench.downloading
                                        enabled: root.workbench.canDownloadBuiltinModel
                                        Layout.fillWidth: true
                                        onClicked: root.workbench.downloadBuiltinModel()
                                    }
                                    PrismButton {
                                        objectName: root.theme.active ? ("openDeleteModelDialogButton") : ""
                                        theme: root.theme
                                        text: "删除模型"
                                        tone: "danger"
                                        enabled: root.workbench.canDeleteBuiltinModel
                                        Layout.fillWidth: true
                                        onClicked: deleteModelDialog.open()
                                    }
                                }

                                Shared.SettingLabel {
                                    theme: root.theme
                                    title: "CUDA 设备"
                                    meta: "LOCAL INFERENCE"
                                    description: "选择本地模型使用的计算设备。"
                                    settingKey: "translation-builtin-device"
                                }
                                PrismComboBox {
                                    theme: root.theme
                                    accessibleName: "CUDA 设备"
                                    settingDescription: "选择本地模型使用的计算设备。"
                                    settingKey: "translation-builtin-device"
                                    model: root.workbench.builtinDeviceNames
                                    itemEnabled: root.workbench.builtinDeviceAvailability
                                    currentIndex: Math.max(0, root.workbench.builtinDeviceValues.indexOf(root.workbench.builtinCudaDevice))
                                    Layout.fillWidth: true
                                    onActivated: index => {
                                        if (index >= 0 && index < root.workbench.builtinDeviceValues.length)
                                            root.workbench.setBuiltinCudaDevice(root.workbench.builtinDeviceValues[index])
                                    }
                                }

                                Shared.SettingLabel {
                                    theme: root.theme
                                    title: "并行槽"
                                    meta: "1—32"
                                    description: "设置本地模型同时处理的请求数量。"
                                    settingKey: "translation-builtin-parallel"
                                }
                                NumberStepper {
                                    theme: root.theme
                                    accessibleName: "内置模型并行槽"
                                    settingDescription: "设置本地模型同时处理的请求数量。"
                                    settingKey: "translation-builtin-parallel"
                                    value: root.workbench.builtinParallel
                                    minimum: 1
                                    maximum: 32
                                    Layout.fillWidth: true
                                    onEdited: value => root.workbench.setBuiltinParallel(value)
                                }

                                Shared.SettingLabel {
                                    theme: root.theme
                                    title: "KV Cache"
                                    meta: "PRECISION"
                                    description: "选择本地模型上下文缓存的精度。"
                                    settingKey: "translation-builtin-cache"
                                }
                                PrismComboBox {
                                    theme: root.theme
                                    accessibleName: "KV Cache 精度"
                                    settingDescription: "选择本地模型上下文缓存的精度。"
                                    settingKey: "translation-builtin-cache"
                                    model: root.workbench.builtinKvCacheOptions
                                    currentIndex: Math.max(0, root.workbench.builtinKvCacheOptions.indexOf(root.workbench.builtinKvCacheType))
                                    Layout.fillWidth: true
                                    onActivated: index => {
                                        if (index >= 0 && index < root.workbench.builtinKvCacheOptions.length)
                                            root.workbench.setBuiltinKvCacheType(root.workbench.builtinKvCacheOptions[index])
                                    }
                                }

                                Text {
                                    text: root.workbench.builtinContextSummary
                                    color: root.theme.textDim
                                    font.family: root.theme.monoFontFor(text)
                                    font.pixelSize: 12
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }

                            ColumnLayout {
                                objectName: root.theme.active ? ("externalSettings") : ""
                                visible: root.workbench.backend === "external"
                                Layout.fillWidth: true
                                spacing: root.prism ? 8 : 11
                                Layout.topMargin: root.prism ? 11 : 0

                                Shared.ReadingFieldLabel {
                                    theme: root.theme
                                    title: "API 服务器"
                                    meta: root.prism ? "" : "BASE URL"
                                    description: "设置外部翻译服务的地址。"
                                    settingKey: "translation-external-url"
                                }
                                PrismTextField {
                                    theme: root.theme
                                    accessibleName: "API 服务器"
                                    underline: root.prism
                                    font.family: root.prism ? "Consolas" : root.theme.uiFontFor(text)
                                    Layout.preferredHeight: root.prism ? 38 : implicitHeight
                                    settingDescription: "设置外部翻译服务的地址。"
                                    settingKey: "translation-external-url"
                                    text: root.workbench.baseUrl
                                    placeholderText: "http://127.0.0.1:8000/v1"
                                    Layout.fillWidth: true
                                    onTextEdited: root.workbench.setBaseUrl(text)
                                }

                                Shared.ReadingFieldLabel {
                                    theme: root.theme
                                    title: "API 密钥"
                                    meta: root.prism ? root.workbench.apiKeyStatusText.split(" · ")[0]
                                                     : root.workbench.apiKeyStatusText
                                    Layout.topMargin: root.prism ? 9 : 0
                                    description: "设置访问外部翻译服务所需的密钥。" + (root.prism ? root.workbench.apiKeyStatusText : "")
                                    settingKey: "translation-external-key"
                                }
                                PrismTextField {
                                    id: apiKeyDraft
                                    theme: root.theme
                                    accessibleName: "API 密钥"
                                    underline: root.prism
                                    Layout.preferredHeight: root.prism ? 38 : implicitHeight
                                    settingDescription: "设置访问外部翻译服务所需的密钥。"
                                    settingKey: "translation-external-key"
                                    text: ""
                                    echoMode: TextInput.Password
                                    passwordCharacter: "●"
                                    placeholderText: root.workbench.apiKeyConfigured
                                                     ? "输入本地密钥以覆盖当前来源"
                                                     : "输入密钥"
                                    Layout.fillWidth: true
                                    onTextEdited: root.workbench.setApiKey(text)
                                }
                                PrismButton {
                                    theme: root.theme
                                    text: "清除本地密钥"
                                    tone: "danger"
                                    quiet: root.prism
                                    Layout.preferredHeight: root.prism ? 25 : implicitHeight
                                    Layout.alignment: Qt.AlignRight
                                    enabled: root.workbench.apiKeyOverrideConfigured || apiKeyDraft.text.length > 0
                                    Layout.fillWidth: !root.prism
                                    onClicked: {
                                        apiKeyDraft.clear()
                                        root.workbench.clearApiKey()
                                    }
                                }

                                Shared.ReadingFieldLabel {
                                    theme: root.theme
                                    title: "模型"
                                    meta: root.prism ? "" : "MODEL ID"
                                    Layout.topMargin: root.prism ? 2 : 0
                                    description: "设置外部翻译服务使用的模型名称。"
                                    settingKey: "translation-external-model"
                                }
                                PrismComboBox {
                                    id: externalModelSelector
                                    objectName: root.theme.active ? ("externalModelSelector") : ""
                                    theme: root.theme
                                    accessibleName: "模型 ID"
                                    underline: root.prism
                                    font.family: root.prism ? "Consolas" : root.theme.uiFontFor(displayText)
                                    Layout.preferredHeight: root.prism ? 38 : implicitHeight
                                    settingDescription: "设置外部翻译服务使用的模型名称。"
                                    settingKey: "translation-external-model"
                                    model: root.workbench.modelNames
                                    currentIndex: root.workbench.modelNames.indexOf(root.workbench.model)
                                    editable: true
                                    editText: root.workbench.model
                                    Layout.fillWidth: true
                                    onActivated: index => root.workbench.setModel(root.workbench.modelNames[index])
                                    contentItem: TextField {
                                        objectName: root.theme.active ? ("externalModelEditor") : ""
                                        text: externalModelSelector.editText
                                        placeholderText: "模型 ID"
                                        Accessible.name: "模型 ID"
                                        color: root.theme.text
                                        placeholderTextColor: root.theme.textDim
                                        selectionColor: root.theme.accent
                                        selectedTextColor: root.theme.ink
                                        font: externalModelSelector.font
                                        verticalAlignment: TextInput.AlignVCenter
                                        selectByMouse: true
                                        padding: 0
                                        background: null
                                        onTextEdited: root.workbench.setModel(text)
                                    }
                                }
                                PrismButton {
                                    theme: root.theme
                                    text: "连接并读取模型"
                                    primary: root.prism
                                    angular: root.prism
                                    Layout.preferredHeight: root.prism ? 39 : implicitHeight
                                    Layout.topMargin: root.prism ? 5 : 0
                                    Layout.fillWidth: true
                                    onClicked: {
                                        root.workbench.testConnection()
                                        root.visualAction("trace")
                                    }
                                }

                                GridLayout {
                                    columns: root.prism ? 2 : 1
                                    rowSpacing: 11
                                    columnSpacing: 8
                                    Layout.fillWidth: true
                                    Layout.topMargin: root.prism ? 8 : 0

                                    Shared.ReadingFieldLabel {
                                        theme: root.theme
                                        title: "最大并发"
                                        meta: root.prism ? "" : "1—32"
                                        description: "设置同时提交给外部翻译服务的请求数量。"
                                        settingKey: "translation-external-concurrency"
                                    }
                                    NumberStepper {
                                        theme: root.theme
                                        accessibleName: "最大并发"
                                        flat: root.prism
                                        settingDescription: "设置同时提交给外部翻译服务的请求数量。"
                                        settingKey: "translation-external-concurrency"
                                        value: root.workbench.maxConcurrency
                                        minimum: 1
                                        maximum: 32
                                        Layout.fillWidth: true
                                        onEdited: value => root.workbench.setMaxConcurrency(value)
                                    }
                                }
                            }

                            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: root.theme.line }

                            Shared.SettingLabel {
                                theme: root.theme
                                title: "当前游戏提示词"
                                meta: "PROFILE SCOPE"
                                description: "为当前游戏设置发送给翻译服务的专用提示词。"
                                settingKey: "translation-prompt"
                            }
                            TextArea {
                                id: promptEditor
                                objectName: root.theme.active ? ("profilePromptEditor") : ""
                                Accessible.name: "当前游戏提示词"
                                Shared.SettingHint {
                                    theme: root.theme
                                    target: promptEditor
                                    description: "为当前游戏设置发送给翻译服务的专用提示词。"
                                    settingKey: "translation-prompt"
                                }
                                enabled: root.workbench.hasProfile
                                text: root.workbench.customPrompt
                                placeholderText: "留空使用内置默认提示词"
                                color: root.theme.text
                                placeholderTextColor: root.theme.textDim
                                selectionColor: root.theme.accent
                                selectedTextColor: root.theme.ink
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 14
                                wrapMode: TextEdit.Wrap
                                Layout.fillWidth: true
                                Layout.preferredHeight: 116
                                onTextChanged: {
                                    if (activeFocus)
                                        root.workbench.setCustomPrompt(text)
                                }
                                background: Rectangle {
                                    color: root.theme.inputSurface
                                    border.color: promptEditor.activeFocus ? root.theme.accent : root.theme.lineStrong
                                    border.width: promptEditor.activeFocus ? 2 : 1
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                PrismButton {
                                    theme: root.theme
                                    text: "恢复默认"
                                    enabled: root.workbench.hasProfile
                                    Layout.fillWidth: true
                                    onClicked: root.workbench.resetCustomPrompt()
                                }
                                PrismButton {
                                    theme: root.theme
                                    primary: true
                                    text: "保存提示词"
                                    enabled: root.workbench.hasProfile
                                    Layout.fillWidth: true
                                    onClicked: root.workbench.saveCustomPrompt()
                                }
                            }
                        }
                    }

                    PairEditor {
                        objectName: root.theme.active ? ("glossaryEditor") : ""
                        theme: root.theme
                        initialEntries: root.workbench.glossaryEntries
                        initialDirty: root.workbench.glossaryDirty
                        revisionKey: root.workbench.currentProfileId + ":" + root.workbench.profileRevision
                        flatRows: root.prism
                        glossaryLayout: root.prism
                        Layout.rightMargin: root.prism ? 17 : 0
                        sourceTitle: "原文 / 术语"
                        targetTitle: "固定译法"
                        saveText: "保存术语表"
                        settingDescription: "编辑当前游戏的原文与固定译文对应关系。"
                        settingKey: "translation-glossary"
                        enabled: root.workbench.hasProfile
                        onDraftChanged: entries => root.workbench.setGlossaryDraft(entries)
                        onSaveRequested: entries => root.workbench.saveGlossary(entries)
                    }
                }
            }
        }
    }
}
