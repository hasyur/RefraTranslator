import QtQuick

Text {
    required property var workbench

    color: workbench.overlayTextColor
    style: workbench.overlayOutlineEnabled ? Text.Outline : Text.Normal
    styleColor: workbench.overlayOutlineColor
    font.family: workbench.overlayFontFamily
    font.weight: Font.DemiBold
    textFormat: Text.PlainText
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
}
