import QtQuick 2.15
import QtQuick.Effects
import qs.Commons

// Frosted glass backdrop for floating overlays (menus, dialogs, command
// palette, dropdowns, transfer cards). Captures the region of `sourceItem`
// directly behind `targetItem` and blurs it with QtQuick.Effects.MultiEffect,
// masked to `radius`, then layers a translucent tint and subtle specular sheen.
//
// Zero idle cost: the ShaderEffectSource + MultiEffect live inside a Loader
// that only activates while visible with valid geometry and a non-null source.
// When `sourceItem` is null or `Style.glass.enabled` is false, it degrades
// cleanly to just the tinted surface (no blur nodes created).
Item {
  id: root

  property Item sourceItem: null
  property Item targetItem: parent
  property real radius: Style.cornerRadius
  property real blurAmount: Style.glass.blur
  property int blurMax: Style.glass.blurMax
  property real saturation: Style.glass.saturation
  property color tintColor: Util.alpha(Color.background, Style.glass.overlayAlpha)
  property real sheenAlpha: Style.glass.sheenAlpha
  property bool active: true
  property bool clampSourceToBounds: false

  readonly property bool blurActive: root.active
    && Style.glass.enabled
    && root.blurAmount > 0
    && root.visible
    && root.sourceItem !== null
    && root.targetItem !== null
    && root.width > 0
    && root.height > 0
    && root.sourceItem.width > 0
    && root.sourceItem.height > 0

  // True whenever this backdrop paints a complete frosted fill (blur + tint),
  // so host BorderSurface items can set `color: "transparent"` and avoid
  // double-tinting on top of the blurred image.
  readonly property bool fillsSurface: root.blurActive

  property rect _sourceRect: Qt.rect(0, 0, 0, 0)

  function syncSourceRect() {
    if (!root.sourceItem || !root.targetItem || root.width <= 0 || root.height <= 0)
      return
    var pt = root.mapToItem(root.sourceItem, 0, 0)
    var sx = pt.x
    var sy = pt.y
    var sw = root.width
    var sh = root.height
    if (root.clampSourceToBounds) {
      if (sx < 0) { sw += sx; sx = 0 }
      if (sy < 0) { sh += sy; sy = 0 }
      if (sx + sw > root.sourceItem.width) sw = root.sourceItem.width - sx
      if (sy + sh > root.sourceItem.height) sh = root.sourceItem.height - sy
      if (sw < 0) sw = 0
      if (sh < 0) sh = 0
    }
    root._sourceRect = Qt.rect(sx, sy, sw, sh)
  }

  onVisibleChanged: if (visible) syncSourceRect()
  onSourceItemChanged: syncSourceRect()
  onTargetItemChanged: syncSourceRect()
  onXChanged: if (visible) syncSourceRect()
  onYChanged: if (visible) syncSourceRect()
  onWidthChanged: if (visible) syncSourceRect()
  onHeightChanged: if (visible) syncSourceRect()
  Component.onCompleted: syncSourceRect()

  Connections {
    target: root.targetItem
    ignoreUnknownSignals: true
    function onXChanged() { if (root.visible) root.syncSourceRect() }
    function onYChanged() { if (root.visible) root.syncSourceRect() }
    function onWidthChanged() { if (root.visible) root.syncSourceRect() }
    function onHeightChanged() { if (root.visible) root.syncSourceRect() }
    function onScaleChanged() { if (root.visible) root.syncSourceRect() }
  }

  Connections {
    target: root.sourceItem
    ignoreUnknownSignals: true
    function onWidthChanged() { if (root.visible) root.syncSourceRect() }
    function onHeightChanged() { if (root.visible) root.syncSourceRect() }
  }

  Loader {
    id: blurLoader
    anchors.fill: parent
    active: root.blurActive

    sourceComponent: Item {
      anchors.fill: parent

      ShaderEffectSource {
        id: captured
        anchors.fill: parent
        sourceItem: root.sourceItem
        sourceRect: root._sourceRect
        live: true
        hideSource: false
        smooth: true
        visible: false
      }

      Rectangle {
        id: maskRect
        anchors.fill: parent
        radius: root.radius
        color: "white"
        visible: false
        layer.enabled: root.radius > 0
        layer.smooth: true
      }

      MultiEffect {
        anchors.fill: parent
        source: captured
        autoPaddingEnabled: false
        blurEnabled: true
        blur: root.blurAmount
        blurMax: root.blurMax
        saturation: root.saturation
        maskEnabled: root.radius > 0
        maskSource: root.radius > 0 ? maskRect : null
      }
    }
  }

  // Translucent frosted tint layered over the blurred backdrop.
  Rectangle {
    anchors.fill: parent
    radius: root.radius
    color: root.tintColor
    visible: root.fillsSurface
  }

  // Subtle top-to-bottom specular light gradient for glass depth.
  Rectangle {
    anchors.fill: parent
    radius: root.radius
    visible: root.fillsSurface && root.sheenAlpha > 0
    gradient: Gradient {
      GradientStop { position: 0.0; color: Util.alpha(Color.foreground, root.sheenAlpha) }
      GradientStop { position: 0.42; color: Util.alpha(Color.foreground, root.sheenAlpha * 0.25) }
      GradientStop { position: 1.0; color: "transparent" }
    }
  }
}
