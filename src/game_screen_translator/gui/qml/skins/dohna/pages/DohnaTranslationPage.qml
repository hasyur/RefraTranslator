pragma ComponentBehavior: Bound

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
    readonly property bool compact: height < 580
    readonly property bool builtin: workbench.backend === "builtin"
    property int transitionSerial: 0
    property bool pageMotionEnabled: false
    property alias settingsScroll: translationFormScroll
    signal visualAction(string action)

    function selectBackend(index) {
        root.workbench.setBackend(index === 0 ? "builtin" : "external")
        root.visualAction("trace")
    }

    component SettingRow: DohnaInputRow {
        theme: root.theme
        compact: root.compact
    }
    component FieldRow: SettingRow {
        labelWidth: Math.round(width * 0.32)
    }
    component InputField: PrismTextField {
        theme: root.theme
        Layout.fillWidth: true
        Layout.preferredHeight: 36
        leftPadding: 4
        rightPadding: 4
        background: DohnaInputLine { theme: root.theme; focused: parent.activeFocus }
    }
    component InputCombo: DohnaInputCombo {
        theme: root.theme
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredHeight: 36
        leftPadding: 4
    }
    component SectionTitle: Text {
        color: root.theme.innerInk
        font.family: root.theme.uiFontFor(text)
        font.pixelSize: root.compact ? 18 : 22
        font.bold: true
        Layout.fillWidth: true
    }

    PrismDialog {
        id: deleteModelDialog
        objectName: root.theme.active ? "deleteModelDialog" : ""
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

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 53

            RowLayout {
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.bottomMargin: root.compact ? 4 : 1
                spacing: root.compact ? 39 : 54

                component ModeTab: DohnaInputTab {
                    required property string mode
                    objectName: root.theme.active ? "translationTab-" + mode : ""
                    theme: root.theme
                    compact: root.compact
                    selected: mode === root.sideMode
                    Layout.fillHeight: true
                    onClicked: root.appShell.setTranslationSideMode(mode)
                }

                ModeTab { mode: "settings"; text: "翻译设置" }
                ModeTab { mode: "glossary"; text: "术语与上次译文" }
            }

            Rectangle {
                anchors.bottom: parent.bottom
                width: parent.width
                height: 1
                color: root.theme.innerRule
            }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.sideMode === "glossary" ? 1 : 0

            DohnaInputScroll {
                id: translationFormScroll
                objectName: root.theme.active ? "translationSettingsScroll" : ""
                theme: root.theme
                appShell: root.appShell
                pageKey: "TRANSLATION"
                scrollKey: "settingsForm"
                rememberPosition: root.workbench.currentPage === pageKey
                contentHeight: form.implicitHeight

                ColumnLayout {
                    id: form
                    objectName: root.theme.active ? "translationSecondaryPanel" : ""
                    width: translationFormScroll.width - translationFormScroll.contentInset
                    spacing: 0

                    SettingRow {
                        title: "翻译后端"
                        Item { Layout.fillWidth: true }
                        DohnaInputAction {
                            objectName: root.theme.active ? "translationTraceAction" : ""
                            theme: root.theme
                            text: "内置本地模型"
                            selected: root.builtin
                            onClicked: root.selectBackend(0)
                        }
                        DohnaInputAction {
                            objectName: root.theme.active ? "externalBackendAction" : ""
                            theme: root.theme
                            text: "外部 API"
                            selected: !root.builtin
                            Layout.preferredWidth: 108
                            onClicked: root.selectBackend(1)
                        }
                    }

                    ColumnLayout {
                        objectName: root.theme.active ? "builtinSettings" : ""
                        visible: root.builtin
                        Layout.fillWidth: true
                        spacing: 0

                        FieldRow {
                            title: "内置模型"
                            InputCombo {
                                accessibleName: "内置翻译模型"
                                settingDescription: "选择用于本地翻译的模型文件。"
                                settingKey: "translation-builtin-model"
                                model: root.workbench.builtinModelNames
                                currentIndex: Math.max(0, root.workbench.builtinModelIds.indexOf(root.workbench.builtinModel))
                                enabled: !root.workbench.downloading
                                onActivated: index => {
                                    if (index >= 0 && index < root.workbench.builtinModelIds.length)
                                        root.workbench.setBuiltinModel(root.workbench.builtinModelIds[index])
                                }
                            }
                        }

                        SettingRow {
                            title: "模型状态"
                            Text {
                                text: root.workbench.localModelStatus
                                color: root.theme.innerMuted
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                wrapMode: Text.Wrap
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                            }
                            DohnaInputAction {
                                objectName: root.theme.active ? "downloadBuiltinModelButton" : ""
                                theme: root.theme
                                text: root.workbench.modelInstallActionText
                                selected: !root.workbench.downloading
                                enabled: root.workbench.canDownloadBuiltinModel
                                onClicked: root.workbench.downloadBuiltinModel()
                            }
                            DohnaInputAction {
                                objectName: root.theme.active ? "openDeleteModelDialogButton" : ""
                                theme: root.theme
                                text: "删除模型"
                                link: true
                                enabled: root.workbench.canDeleteBuiltinModel
                                onClicked: deleteModelDialog.open()
                            }
                        }

                        ProgressBar {
                            id: downloadProgress
                            visible: root.workbench.downloading || root.workbench.downloadProgress > 0
                            from: 0
                            to: 100
                            value: root.workbench.downloadProgress
                            Layout.fillWidth: true
                            background: Rectangle { color: root.theme.innerRule; implicitHeight: 4 }
                            contentItem: Item {
                                implicitHeight: 4
                                Rectangle {
                                    width: parent.width * downloadProgress.position
                                    height: parent.height
                                    color: root.theme.accent
                                }
                            }
                        }

                        FieldRow {
                            title: "CUDA 设备"
                            InputCombo {
                                accessibleName: "CUDA 设备"
                                settingDescription: "选择本地模型使用的计算设备。"
                                settingKey: "translation-builtin-device"
                                model: root.workbench.builtinDeviceNames
                                itemEnabled: root.workbench.builtinDeviceAvailability
                                currentIndex: Math.max(0, root.workbench.builtinDeviceValues.indexOf(root.workbench.builtinCudaDevice))
                                onActivated: index => {
                                    if (index >= 0 && index < root.workbench.builtinDeviceValues.length)
                                        root.workbench.setBuiltinCudaDevice(root.workbench.builtinDeviceValues[index])
                                }
                            }
                        }

                        SettingRow {
                            title: "并行槽"
                            Item { Layout.fillWidth: true }
                            DohnaInputStepper {
                                theme: root.theme
                                accessibleName: "内置模型并行槽"
                                settingDescription: "设置本地模型同时处理的请求数量。"
                                settingKey: "translation-builtin-parallel"
                                value: root.workbench.builtinParallel
                                minimum: 1
                                maximum: 32
                                Layout.preferredWidth: 170
                                onEdited: value => root.workbench.setBuiltinParallel(value)
                            }
                        }

                        FieldRow {
                            title: "KV Cache"
                            InputCombo {
                                accessibleName: "KV Cache 精度"
                                settingDescription: "选择本地模型上下文缓存的精度。"
                                settingKey: "translation-builtin-cache"
                                model: root.workbench.builtinKvCacheOptions
                                currentIndex: Math.max(0, root.workbench.builtinKvCacheOptions.indexOf(root.workbench.builtinKvCacheType))
                                onActivated: index => {
                                    if (index >= 0 && index < root.workbench.builtinKvCacheOptions.length)
                                        root.workbench.setBuiltinKvCacheType(root.workbench.builtinKvCacheOptions[index])
                                }
                            }
                        }

                        Text {
                            text: root.workbench.builtinContextSummary
                            color: root.theme.innerMuted
                            font.family: root.theme.monoFontFor(text)
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                            Layout.topMargin: 10
                            Layout.fillWidth: true
                        }
                    }

                    ColumnLayout {
                        objectName: root.theme.active ? "externalSettings" : ""
                        visible: !root.builtin
                        Layout.fillWidth: true
                        spacing: 0

                        FieldRow {
                            title: "API 服务器"
                            InputField {
                                objectName: root.theme.active ? "externalApiUrlEditor" : ""
                                accessibleName: "API 服务器"
                                settingDescription: "设置外部翻译服务的地址。"
                                settingKey: "translation-external-url"
                                font.family: root.theme.monoFontFor(text)
                                text: root.workbench.baseUrl
                                placeholderText: "http://127.0.0.1:8000/v1"
                                onTextEdited: root.workbench.setBaseUrl(text)
                            }
                        }

                        FieldRow {
                            title: "API 密钥"
                            InputField {
                                id: apiKeyDraft
                                objectName: root.theme.active ? "externalApiKeyEditor" : ""
                                readonly property string profileId: root.workbench.currentProfileId
                                accessibleName: "API 密钥"
                                settingDescription: "设置访问外部翻译服务所需的密钥。 " + root.workbench.apiKeyStatusText
                                settingKey: "translation-external-key"
                                echoMode: TextInput.Password
                                passwordCharacter: "●"
                                placeholderText: root.workbench.apiKeyConfigured
                                                 ? "输入本地密钥以覆盖当前来源" : "输入密钥"
                                onTextEdited: root.workbench.setApiKey(text)
                                onProfileIdChanged: text = ""
                            }
                            DohnaInputAction {
                                objectName: root.theme.active ? "externalApiKeyClear" : ""
                                theme: root.theme
                                text: "清除本地密钥"
                                link: true
                                visible: root.workbench.apiKeyOverrideConfigured || apiKeyDraft.text.length > 0
                                onClicked: {
                                    apiKeyDraft.clear()
                                    root.workbench.clearApiKey()
                                }
                            }
                        }

                        FieldRow {
                            title: "模型"
                            Item {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 36

                                DohnaInputLine {
                                    anchors.fill: parent
                                    theme: root.theme
                                    focused: modelEditor.activeFocus || externalModelSelector.activeFocus
                                }

                                InputField {
                                    id: modelEditor
                                    objectName: root.theme.active ? "externalModelEditor" : ""
                                    anchors.fill: parent
                                    anchors.rightMargin: externalModelSelector.visible ? 32 : 0
                                    z: 1
                                    text: root.workbench.model
                                    placeholderText: "模型 ID"
                                    accessibleName: "模型 ID"
                                    settingDescription: "设置外部翻译服务使用的模型名称。"
                                    settingKey: "translation-external-model"
                                    font.family: root.theme.monoFontFor(text)
                                    background: null
                                    onTextEdited: root.workbench.setModel(text)
                                }

                                InputCombo {
                                    id: externalModelSelector
                                    objectName: root.theme.active ? "externalModelSelector" : ""
                                    anchors.fill: parent
                                    accessibleName: "从服务返回的模型中选择"
                                    visible: count > 1 || (count === 1 && currentIndex < 0)
                                    displayText: ""
                                    model: root.workbench.modelNames
                                    currentIndex: root.workbench.modelNames.indexOf(root.workbench.model)
                                    background: null
                                    onActivated: index => {
                                        if (index >= 0 && index < count)
                                            root.workbench.setModel(root.workbench.modelNames[index])
                                    }
                                }
                            }
                        }

                        SettingRow {
                            title: "连接状态"
                            Text {
                                objectName: root.theme.active ? "externalConnectionState" : ""
                                text: root.workbench.connectionState
                                color: root.theme.innerMuted
                                font.family: root.theme.uiFontFor(text)
                                font.pixelSize: 13
                                wrapMode: Text.Wrap
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                            }
                            DohnaInputAction {
                                objectName: root.theme.active ? "externalTestConnection" : ""
                                theme: root.theme
                                text: "连接并读取模型"
                                selected: true
                                Layout.preferredWidth: 156
                                onClicked: {
                                    root.workbench.testConnection()
                                    root.visualAction("trace")
                                }
                            }
                        }
                    }

                    Text {
                        text: "当前游戏提示词"
                        color: root.theme.innerInk
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: root.compact ? 17 : 21
                        font.bold: true
                        Layout.topMargin: 14
                        Layout.bottomMargin: 8
                    }

                    TextArea {
                        id: promptEditor
                        objectName: root.theme.active ? "profilePromptEditor" : ""
                        Accessible.name: "当前游戏提示词"
                        enabled: root.workbench.hasProfile
                        text: root.workbench.customPrompt
                        placeholderText: "留空使用内置默认提示词"
                        color: root.theme.text
                        placeholderTextColor: root.theme.textDim
                        selectionColor: root.theme.accent
                        selectedTextColor: root.theme.innerInk
                        font.family: root.theme.uiFontFor(text.length > 0 ? text : placeholderText)
                        font.pixelSize: 15
                        padding: 12
                        wrapMode: TextEdit.Wrap
                        selectByMouse: true
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(66, contentHeight + topPadding + bottomPadding)
                        onTextChanged: {
                            if (activeFocus)
                                root.workbench.setCustomPrompt(text)
                        }
                        background: Rectangle {
                            color: "#efeae6"
                            border.color: root.theme.accentText
                            border.width: promptEditor.activeFocus ? 1 : 0
                        }
                        Shared.SettingHint {
                            theme: root.theme
                            target: promptEditor
                            description: "为当前游戏设置发送给翻译服务的专用提示词。"
                            settingKey: "translation-prompt"
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 8
                        Item { Layout.fillWidth: true }
                        DohnaInputAction {
                            objectName: root.theme.active ? "resetPromptAction" : ""
                            theme: root.theme
                            text: "恢复默认"
                            enabled: root.workbench.hasProfile
                            onClicked: root.workbench.resetCustomPrompt()
                        }
                        DohnaInputAction {
                            objectName: root.theme.active ? "savePromptAction" : ""
                            theme: root.theme
                            selected: true
                            text: "保存提示词"
                            enabled: root.workbench.hasProfile
                            onClicked: root.workbench.saveCustomPrompt()
                        }
                    }

                    SettingRow {
                        visible: !root.builtin
                        title: "最大并发"
                        Layout.topMargin: root.compact ? 34 : 10
                        Item { Layout.fillWidth: true }
                        DohnaInputStepper {
                            theme: root.theme
                            accessibleName: "最大并发"
                            settingDescription: "设置同时提交给外部翻译服务的请求数量。"
                            settingKey: "translation-external-concurrency"
                            value: root.workbench.maxConcurrency
                            minimum: 1
                            maximum: 32
                            Layout.preferredWidth: 170
                            onEdited: value => root.workbench.setMaxConcurrency(value)
                        }
                    }
                }
            }

            ColumnLayout {
                objectName: root.theme.active ? "translationGlossaryAndHistory" : ""
                spacing: root.compact ? 8 : 12

                SectionTitle {
                    objectName: root.theme.active ? "translationHistoryHeading" : ""
                    text: "上次译文"
                    Layout.topMargin: root.compact ? 16 : 21
                }

                DohnaInputResults {
                    id: history
                    theme: root.theme
                    workbench: root.workbench
                    translation: true
                    compactPresentation: true
                    Layout.fillWidth: true
                    Layout.minimumHeight: history.hasResults ? 88 : 76
                    Layout.preferredHeight: history.hasResults
                                            ? Math.max(88, Math.min(history.resultsContentHeight,
                                                                    root.compact ? 145 : 178))
                                            : 78
                    Layout.maximumHeight: Layout.preferredHeight
                    Layout.bottomMargin: 5
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: root.theme.innerRule
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 3

                    SectionTitle {
                        objectName: root.theme.active ? "translationGlossaryHeading" : ""
                        text: "术语表"
                    }
                    Text {
                        visible: root.workbench.hasProfile
                        text: glossary.entryCount + " 条"
                        color: root.theme.innerMuted
                        font.family: root.theme.uiFontFor(text)
                        font.pixelSize: 13
                    }
                }

                PairEditor {
                    id: glossary
                    objectName: root.theme.active ? "glossaryEditor" : ""
                    theme: root.theme
                    initialEntries: root.workbench.glossaryEntries
                    initialDirty: root.workbench.glossaryDirty
                    revisionKey: root.workbench.currentProfileId + ":" + root.workbench.profileRevision
                    flatRows: true
                    glossaryLayout: true
                    correctionTable: true
                    compactTable: true
                    sourceTitle: "原文 / 术语"
                    targetTitle: "固定译法"
                    saveText: "保存术语表"
                    settingDescription: "编辑当前游戏的原文与固定译文对应关系。"
                    settingKey: "translation-glossary"
                    enabled: root.workbench.hasProfile
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 152
                    Layout.preferredHeight: 46 + Math.min(root.compact ? 3 : 4, Math.max(1, entryCount))
                                            * correctionRowHeight + 57
                                            + (dirty || errorText.length > 0 ? 23 : 0)
                    Layout.maximumHeight: Layout.preferredHeight
                    onDraftChanged: entries => root.workbench.setGlossaryDraft(entries)
                    onSaveRequested: entries => root.workbench.saveGlossary(entries)
                }

                Item { Layout.fillHeight: true }
            }
        }
    }
}
