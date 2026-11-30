pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root

    required property var theme
    required property var titles
    required property var tabNames
    required property int currentIndex
    required property bool compact
    signal tabRequested(int index)

    implicitHeight: root.compact ? 53 : 68

    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: "#ccc4c4"
    }

    RowLayout {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        spacing: root.compact ? 38 : 78

        Repeater {
            model: root.titles

            Button {
                id: tab
                required property int index
                required property string modelData
                readonly property bool selected: root.currentIndex === index

                objectName: root.theme.active ? root.tabNames[index] : ""
                Accessible.role: Accessible.PageTab
                Accessible.checkable: true
                Accessible.checked: selected
                Layout.fillHeight: true
                topPadding: 0
                bottomPadding: root.compact ? 10 : 16
                leftPadding: 0
                rightPadding: 0
                text: modelData
                hoverEnabled: true
                onClicked: root.tabRequested(index)

                background: Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 4
                    color: tab.selected ? "#ff2589"
                           : tab.activeFocus ? root.theme.accentText : "transparent"
                }

                contentItem: Text {
                    text: tab.text
                    color: tab.selected ? "#211b27"
                           : tab.hovered || tab.activeFocus ? root.theme.accentText : "#655e69"
                    font.family: root.theme.uiFontFor(text)
                    font.pixelSize: tab.selected ? (root.compact ? 26 : 32) : (root.compact ? 17 : 21)
                    font.weight: tab.selected ? Font.Black : Font.DemiBold
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }
}
