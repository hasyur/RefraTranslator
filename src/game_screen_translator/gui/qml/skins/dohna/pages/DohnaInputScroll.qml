pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import "../../../shared" as Shared

Flickable {
    id: root

    required property var theme
    required property var appShell
    required property string pageKey
    property string scrollKey: ""
    property bool rememberPosition: false
    readonly property real contentInset: bar.visible ? bar.contentInset : 0

    contentWidth: width
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: Shared.PrismScrollBar { id: bar; theme: root.theme }

    Shared.FocusScrollGuard { flickable: root }

    Shared.ScrollPositionSync {
        id: sync
        appShell: root.appShell
        flickable: root
        pageKey: root.pageKey
        scrollKey: root.scrollKey
        active: root.rememberPosition && root.theme.active && root.visible
    }

    onContentYChanged: {
        if (sync.active && !sync.restoring)
            appShell.rememberScrollPosition(pageKey, scrollKey, contentY)
    }
}
