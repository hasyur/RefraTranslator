import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Shapes
import "../../../shared" as Shared

Item {
    id: root

    required property var theme
    property var initialEntries: []
    property string revisionKey: ""
    property string sourceTitle: "原文"
    property string targetTitle: "译文"
    property string saveText: "保存"
    property string settingDescription: ""
    property string settingKey: ""
    property bool initialDirty: false
    property bool flatRows: false
    property bool glossaryLayout: false
    property bool correctionTable: false
    property bool compactTable: false
    property bool showDirtyNote: true
    property bool dirty: false
    property string errorText: ""
    readonly property int entryCount: rows.count
    readonly property bool inlineGlossary: glossaryLayout && correctionTable
    readonly property bool standaloneGlossary: glossaryLayout && !correctionTable
    readonly property real scrollLane: inlineGlossary ? glossaryBar.width + 6 : 0
    readonly property int cellSpacing: correctionTable ? 0 : 8
    readonly property int sourcePadding: correctionTable ? 15 : glossaryLayout ? 12 : 18
    readonly property int targetPadding: correctionTable ? 15 : glossaryLayout ? 12 : 6
    readonly property int correctionRowHeight: compactTable ? 51 : 66
    signal draftChanged(var entries)
    signal saveRequested(var entries)

    implicitHeight: 360

    function reload() {
        rows.clear()
        const source = root.initialEntries || []
        for (let index = 0; index < source.length; ++index) {
            rows.append({
                "source": String(source[index].source || ""),
                "target": String(source[index].target || ""),
                "selected": false
            })
        }
        root.dirty = root.initialDirty
        root.errorText = ""
    }

    function snapshot() {
        const result = []
        for (let index = 0; index < rows.count; ++index) {
            const row = rows.get(index)
            result.push({"source": String(row.source), "target": String(row.target)})
        }
        return result
    }

    function markDirty() {
        root.dirty = true
        root.errorText = ""
        root.draftChanged(root.snapshot())
    }

    function selectRow(rowIndex) {
        for (let index = 0; index < rows.count; ++index)
            rows.setProperty(index, "selected", index === rowIndex)
    }

    function sourceCellWidth(tableWidth) {
        const split = root.glossaryLayout || root.correctionTable ? 0.5 : 0.46
        return Math.max(0, Math.round((tableWidth - cellSpacing) * split))
    }

    function collect() {
        const result = []
        for (let index = 0; index < rows.count; ++index) {
            const row = rows.get(index)
            const source = String(row.source).trim()
            const target = String(row.target).trim()
            if ((source.length > 0) !== (target.length > 0)) {
                root.errorText = "原文和译文必须同时填写。"
                return null
            }
            if (source.length > 0)
                result.push({"source": source, "target": target})
        }
        root.errorText = ""
        return result
    }

    onRevisionKeyChanged: reload()
    onInitialDirtyChanged: {
        if (root.initialDirty)
            root.dirty = true
    }
    Component.onCompleted: reload()

    Connections {
        target: root.theme
        function onActiveChanged() {
            if (root.theme.active)
                root.reload()
        }
    }

    ListModel { id: rows }

    function save() {
        const value = root.collect()
        if (value !== null)
            root.saveRequested(value)
    }

    function addRow() {
        rows.append({"source": "", "target": "", "selected": false})
        root.markDirty()
        if (root.correctionTable) {
            const index = rows.count - 1
            root.selectRow(index)
            list.positionViewAtIndex(index, ListView.Contain)
            Qt.callLater(function() {
                const row = list.itemAtIndex(index)
                if (row)
                    row.focusSource()
            })
        }
    }

    function deleteSelected() {
        let removed = 0
        for (let index = rows.count - 1; index >= 0; --index) {
            if (rows.get(index).selected) {
                rows.remove(index)
                ++removed
            }
        }
        if (removed === 0)
            root.errorText = "请先选择需要删除的行。"
        else
            root.markDirty()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: root.correctionTable ? 0 : root.flatRows ? 12 : 10

        RowLayout {
            visible: root.standaloneGlossary
            Layout.fillWidth: true
            Layout.topMargin: 12
            Layout.bottomMargin: 20

            Text {
                text: "当前游戏术语"
                color: root.theme.text
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 17
                font.bold: true
                Layout.fillWidth: true
            }
            Text {
                text: root.entryCount + " 条"
                color: root.theme.textSoft
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 12
            }
        }

        Item {
            id: columnLabels
            Layout.fillWidth: true
            implicitHeight: root.correctionTable ? 46
                            : Math.max(sourceHeading.implicitHeight, targetHeading.implicitHeight)

            Rectangle { anchors.fill: parent; color: "#e9e4e1"; visible: root.correctionTable }
            Rectangle {
                x: (parent.width - root.scrollLane) / 2
                width: 1
                height: parent.height
                color: "#ccc4c4"
                visible: root.correctionTable
            }

            Text {
                id: sourceHeading
                anchors.verticalCenter: parent.verticalCenter
                x: root.flatRows ? root.sourcePadding : 0
                width: Math.max(0, targetHeading.x - x - root.cellSpacing)
                text: root.sourceTitle
                color: root.correctionTable ? "#211b27" : root.flatRows ? root.theme.textSoft : root.theme.textDim
                font.family: root.theme.monoFontFor(text)
                font.pixelSize: root.flatRows ? 14 : 12
                font.bold: root.flatRows
                font.letterSpacing: root.flatRows ? 0 : 0.8
                elide: Text.ElideRight
            }
            Text {
                id: targetHeading
                anchors.verticalCenter: parent.verticalCenter
                x: root.flatRows
                   ? root.sourceCellWidth(columnLabels.width - root.scrollLane) + root.cellSpacing + root.targetPadding
                   : (columnLabels.width + 10
                      + sourceHeading.implicitWidth - implicitWidth) / 2
                width: Math.max(0, columnLabels.width - x)
                text: root.targetTitle
                color: root.correctionTable ? "#211b27" : root.flatRows ? root.theme.textSoft : root.theme.textDim
                font.family: root.theme.monoFontFor(text)
                font.pixelSize: root.flatRows ? 14 : 12
                font.bold: root.flatRows
                font.letterSpacing: root.flatRows ? 0 : 0.8
                elide: Text.ElideRight
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredHeight: root.standaloneGlossary ? rows.count * 60 : -1
            Layout.maximumHeight: root.standaloneGlossary && rows.count > 0
                                  ? rows.count * 60 : Number.POSITIVE_INFINITY
            color: "transparent"
            border.color: root.theme.line
            border.width: root.flatRows ? 0 : 1

            ListView {
                id: list
                objectName: !root.theme.active || !root.correctionTable ? ""
                            : root.inlineGlossary ? "glossaryTableRows" : "correctionTableRows"
                anchors.fill: parent
                anchors.margins: root.flatRows ? 0 : 1
                clip: !root.flatRows || contentHeight > height + 1
                spacing: root.correctionTable ? 0 : 1
                model: rows
                boundsBehavior: Flickable.StopAtBounds

                delegate: Rectangle {
                    id: rowItem
                    required property int index
                    required property string source
                    required property string target
                    required property bool selected

                    width: list.width - root.scrollLane
                    height: root.correctionTable ? root.correctionRowHeight : root.flatRows ? 59 : 54
                    color: root.flatRows ? "transparent" : selected
                           ? Qt.rgba(root.theme.accent.r, root.theme.accent.g, root.theme.accent.b, 0.08)
                           : index % 2 ? Qt.rgba(root.theme.text.r, root.theme.text.g, root.theme.text.b, 0.018) : "transparent"
                    border.color: !root.flatRows && selected ? root.theme.accent : "transparent"
                    focus: false
                    activeFocusOnTab: true

                    function focusSource() { sourceInput.forceActiveFocus() }

                    Keys.onPressed: event => {
                        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                            if (root.flatRows)
                                root.selectRow(index)
                            else
                                rows.setProperty(index, "selected", !selected)
                            event.accepted = true
                        }
                    }

                    MouseArea {
                        anchors.fill: parent
                        onClicked: {
                            rowItem.forceActiveFocus()
                            if (root.flatRows)
                                root.selectRow(rowItem.index)
                            else
                                rows.setProperty(rowItem.index, "selected", !rowItem.selected)
                        }
                    }

                    Rectangle {
                        visible: root.flatRows && rowItem.selected
                        anchors.fill: parent
                        anchors.bottomMargin: root.correctionTable ? 0 : 11
                        color: root.correctionTable ? "#f9e0e8"
                               : root.flatRows ? root.theme.actionSurface : "transparent"

                        Rectangle {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            width: root.correctionTable ? 4 : 3
                            color: root.correctionTable ? "#ff2589" : root.theme.accentText
                        }
                    }

                    Rectangle {
                        visible: root.flatRows
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: root.correctionTable ? 0 : 10
                        height: 1
                        color: root.correctionTable ? "#ccc4c4" : root.theme.line
                    }

                    Rectangle {
                        x: rowItem.width / 2
                        width: 1
                        height: parent.height
                        color: "#ccc4c4"
                        visible: root.correctionTable
                    }

                    RowLayout {
                        id: cells
                        anchors.fill: parent
                        anchors.margins: root.flatRows ? 0 : 6
                        anchors.bottomMargin: root.correctionTable ? 1 : root.flatRows ? 11 : 6
                        spacing: root.cellSpacing

                        Text {
                            visible: !root.flatRows
                            text: String(rowItem.index + 1).padStart(2, "0")
                            color: rowItem.selected ? root.theme.accentText : root.theme.textDim
                            font.family: root.theme.monoFontFor(text)
                            font.pixelSize: 12
                            Layout.preferredWidth: 24
                        }
                        PrismTextField {
                            id: sourceInput
                            objectName: root.theme.active ? ("pairSourceField-" + String(rowItem.index)) : ""
                            theme: root.theme
                            settingDescription: root.settingDescription
                            settingKey: root.settingKey + "-source-" + String(rowItem.index)
                            tableCell: root.flatRows
                            leftPadding: root.flatRows ? root.sourcePadding : 12
                            font.pixelSize: root.flatRows ? 17 : 15
                            Layout.fillHeight: root.correctionTable
                            z: 1
                            text: rowItem.source
                            accessibleName: root.sourceTitle + " " + String(rowItem.index + 1)
                            Layout.fillWidth: !root.flatRows
                            Layout.preferredWidth: root.flatRows ? root.sourceCellWidth(cells.width) : -1
                            Layout.minimumWidth: 0
                            onActiveFocusChanged: {
                                if (root.flatRows && activeFocus)
                                    root.selectRow(rowItem.index)
                            }
                            onTextEdited: {
                                rows.setProperty(rowItem.index, "source", text)
                                root.markDirty()
                            }
                        }
                        PrismTextField {
                            id: targetInput
                            objectName: root.theme.active ? ("pairTargetField-" + String(rowItem.index)) : ""
                            theme: root.theme
                            settingDescription: root.settingDescription
                            settingKey: root.settingKey + "-target-" + String(rowItem.index)
                            tableCell: root.flatRows
                            leftPadding: root.flatRows ? root.targetPadding : 12
                            font.pixelSize: root.flatRows ? 17 : 15
                            Layout.fillHeight: root.correctionTable
                            z: 1
                            text: rowItem.target
                            accessibleName: root.targetTitle + " " + String(rowItem.index + 1)
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            onActiveFocusChanged: {
                                if (root.flatRows && activeFocus)
                                    root.selectRow(rowItem.index)
                            }
                            onTextEdited: {
                                rows.setProperty(rowItem.index, "target", text)
                                root.markDirty()
                            }
                        }
                    }

                    Binding {
                        target: sourceInput
                        property: "background"
                        value: null
                        when: root.correctionTable
                    }
                    Binding {
                        target: targetInput
                        property: "background"
                        value: null
                        when: root.correctionTable
                    }
                }

                ScrollIndicator.vertical: ScrollIndicator { visible: !root.inlineGlossary }

                ScrollBar.vertical: Shared.PrismScrollBar {
                    id: glossaryBar
                    theme: root.theme
                    policy: root.inlineGlossary ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
                }

                WheelHandler {
                    enabled: root.inlineGlossary && list.contentHeight > list.height
                    target: null
                    onWheel: event => {
                        const delta = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.angleDelta.y / 3
                        if (delta === 0)
                            return
                        const minimum = list.originY
                        const maximum = minimum + Math.max(0, list.contentHeight - list.height)
                        list.contentY = Math.max(minimum, Math.min(maximum, list.contentY - delta))
                        event.accepted = true
                    }
                }
            }

            UnavailableState {
                anchors.fill: parent
                anchors.margins: 1
                theme: root.theme
                visible: rows.count === 0 && !root.correctionTable
                eyebrow: "EMPTY"
                title: "尚无条目"
                detail: "添加一行后填写原文和译文。"
            }

            Text {
                anchors.centerIn: parent
                visible: rows.count === 0 && root.correctionTable
                text: root.inlineGlossary
                      ? (root.enabled ? "尚无术语。添加一行后填写原文和固定译法。" : "请先在总览选择配置。")
                      : "尚无人工修订。添加一行后填写原文和译文。"
                color: "#655e69"
                font.family: root.theme.uiFontFor(text)
                font.pixelSize: 14
            }
        }

        Text {
            visible: root.errorText.length > 0 || (root.showDirtyNote && root.dirty)
            text: root.errorText.length > 0 ? root.errorText : "有尚未保存的更改。"
            color: root.errorText.length > 0 ? root.theme.danger : root.theme.amber
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 14
            Layout.fillWidth: true
        }

        RowLayout {
            visible: !root.correctionTable
            Layout.fillWidth: true
            spacing: 8

            PrismButton {
                objectName: root.theme.active && !root.correctionTable ? "addPairRowButton" : ""
                theme: root.theme
                text: root.flatRows ? "＋ 添加一行" : "添加一行"
                quiet: root.flatRows
                tone: root.flatRows ? "accent" : "neutral"
                onClicked: root.addRow()
            }
            Item { Layout.fillWidth: root.glossaryLayout; visible: root.glossaryLayout }
            PrismButton {
                theme: root.theme
                text: "删除选中行"
                quiet: root.flatRows
                onClicked: root.deleteSelected()
            }
            Item { Layout.fillWidth: true; visible: !root.glossaryLayout }
            PrismButton {
                visible: !root.glossaryLayout
                theme: root.theme
                primary: true
                angular: root.flatRows
                Layout.preferredWidth: root.flatRows ? 181 : -1
                text: root.saveText
                onClicked: root.save()
            }
        }

        RowLayout {
            visible: root.correctionTable
            Layout.fillWidth: true
            Layout.topMargin: root.compactTable ? 18 : 24
            spacing: root.compactTable ? 23 : 47

            TableAction {
                objectName: root.theme.active && root.correctionTable ? "addPairRowButton" : ""
                text: "＋ 添加一行"
                onClicked: root.addRow()
            }
            TableAction {
                objectName: !root.theme.active || !root.correctionTable ? ""
                            : root.inlineGlossary ? "deleteGlossaryRow" : "deleteCorrectionRow"
                text: "删除选中行"
                onClicked: root.deleteSelected()
            }
            Item { Layout.fillWidth: true }
            TableAction {
                objectName: !root.theme.active || !root.correctionTable ? ""
                            : root.inlineGlossary ? "saveGlossaryAction" : "saveCorrectionsAction"
                text: root.saveText
                filled: true
                onClicked: root.save()
            }
        }

        Item {
            visible: root.standaloneGlossary
            Layout.fillHeight: true
        }

        PrismButton {
            visible: root.standaloneGlossary
            objectName: root.theme.active && root.standaloneGlossary ? "saveGlossaryAction" : ""
            theme: root.theme
            text: root.saveText
            primary: true
            angular: true
            Layout.fillWidth: true
            Layout.preferredHeight: 39
            onClicked: root.save()
        }
    }

    component TableAction: Button {
        id: action

        property bool filled: false
        implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
        implicitHeight: root.compactTable ? 39 : 45
        leftPadding: filled ? (root.compactTable ? 22 : 39) : 0
        rightPadding: leftPadding
        hoverEnabled: true

        background: Shape {
            visible: action.filled
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                fillColor: action.down ? "#ff2589" : "#211b27"
                strokeColor: action.activeFocus ? root.theme.accentText : "transparent"
                strokeWidth: 2
                startX: 8; startY: 0
                PathLine { x: action.width; y: 0 }
                PathLine { x: action.width - 8; y: action.height }
                PathLine { x: 0; y: action.height }
                PathLine { x: 8; y: 0 }
            }
        }

        contentItem: Text {
            text: action.text
            color: action.filled && !action.down ? "#fffdf7" : "#211b27"
            opacity: action.enabled ? 1 : 0.5
            font.family: root.theme.uiFontFor(text)
            font.pixelSize: 16
            font.weight: Font.DemiBold
            font.underline: action.hovered || action.activeFocus
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }
}
