import QtQuick
import QtQuick.Layouts

Item {
    id: root

    required property var theme
    property string title: ""
    property string meta: ""
    property string englishTitle: ""
    readonly property bool bilingual: theme.refraStyle && !theme.dohna && englishTitle.length > 0

    implicitWidth: labels.implicitWidth
    implicitHeight: bilingual ? 58 : 30

    RowLayout {
        id: labels
        anchors.fill: parent
        spacing: 12

        Text {
            visible: root.bilingual
            text: root.englishTitle
            color: root.theme.text
            font.family: root.theme.displayFontFor(text)
            font.pixelSize: root.width < 260 ? 30 : 38
            font.bold: true
            font.italic: true
            Layout.alignment: Qt.AlignVCenter
        }

        Text {
            objectName: root.theme.active ? ("sectionHeaderTitle") : ""
            text: root.title
            color: root.bilingual ? root.theme.accentText : root.theme.text
            font.family: root.theme.displayFontFor(text)
            font.pixelSize: 18
            font.weight: Font.DemiBold
            font.letterSpacing: root.bilingual ? 0 : 2
            Layout.minimumWidth: root.bilingual ? 0 : -1
            Layout.alignment: Qt.AlignVCenter
            elide: root.bilingual ? Text.ElideRight : Text.ElideNone
        }

        SectionRule {
            theme: root.theme
            visible: !root.bilingual
            Layout.fillWidth: true
            Layout.preferredHeight: implicitHeight
        }

        Item {
            visible: root.bilingual
            Layout.fillWidth: true
        }

        Text {
            visible: root.meta.length > 0
            text: root.meta
            color: root.bilingual ? root.theme.textSoft : root.theme.accentText
            font.family: root.bilingual ? root.theme.uiFontFor(text) : root.theme.monoFontFor(text)
            font.pixelSize: root.bilingual ? 13 : 12
            font.letterSpacing: root.bilingual ? 0 : 1
            Layout.minimumWidth: root.bilingual ? 0 : -1
            elide: root.bilingual ? Text.ElideRight : Text.ElideNone
        }
    }

    Rectangle {
        visible: root.bilingual
        width: root.width
        height: 1
        y: root.height - height
        color: root.theme.line

        Rectangle {
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            width: Math.min(50, parent.width)
            height: 2
            color: root.theme.accentText
        }
    }
}
