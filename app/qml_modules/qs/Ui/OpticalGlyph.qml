import QtQuick 2.15
import qs.Commons

Item {
  id: root

  property string text: ""
  property string fontFamily: Style.font.iconFamily
  property real fontSize: Style.font.body
  property real iconFill: 0
  property int iconWeight: 500
  property color color: Color.foreground
  property bool debugBounds: false

  readonly property int renderedFontSize: Math.max(1, Math.round(fontSize))
  readonly property int renderedOpsz: Math.min(48, Math.max(20, renderedFontSize))
  readonly property var renderedAxes: ({
    "FILL": root.iconFill,
    "GRAD": 0,
    "opsz": root.renderedOpsz,
    "wght": root.iconWeight
  })
  readonly property real tightWidth: Math.max(1, glyphMetrics.tightBoundingRect.width)
  readonly property real horizontalCorrection: glyph.implicitWidth / 2 - (glyphMetrics.tightBoundingRect.x + tightWidth / 2)
  readonly property real paintedCenterX: glyph.x + glyphMetrics.tightBoundingRect.x + tightWidth / 2
  readonly property real baselineY: glyph.y + glyph.baselineOffset

  TextMetrics {
    id: glyphMetrics
    font.family: root.fontFamily
    font.pixelSize: root.renderedFontSize
    font.variableAxes: root.renderedAxes
    text: root.text
  }

  Text {
    id: glyph
    // Keep the shared line box and baseline intact. Correcting only the
    // horizontal painted bounds avoids per-glyph vertical drift.
    anchors.centerIn: parent
    anchors.horizontalCenterOffset: root.horizontalCorrection
    text: root.text
    color: root.color
    font.family: root.fontFamily
    font.pixelSize: root.renderedFontSize
    font.variableAxes: root.renderedAxes
    renderType: Text.NativeRendering
  }

  Rectangle {
    visible: root.debugBounds
    anchors.fill: parent
    color: "transparent"
    border.width: 1
    border.color: "#4488ff"
  }

  Rectangle {
    visible: root.debugBounds
    x: 0
    y: Math.round(root.baselineY)
    width: parent.width
    height: 1
    color: "#44ff88"
  }
}
