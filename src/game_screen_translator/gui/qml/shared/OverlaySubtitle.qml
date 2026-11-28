import QtQuick

Text {
    required property var workbench
    required property int subtitlePixelSize

    color: workbench.overlayTextColor
    style: workbench.overlayOutlineEnabled ? Text.Outline : Text.Normal
    styleColor: workbench.overlayOutlineColor
    font: workbench.overlayFontAtSize(workbench.overlayFont, subtitlePixelSize)
    textFormat: Text.PlainText
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
}
