.pragma library

// Smooth (animated) scrolling for the file listings. Both the active list/
// grid (ActiveFileList.qml) and the background panels' list/grid
// (BackgroundPanel.qml) are `interactive: false` so wheel events are
// reimplemented by hand in MouseAreas -- and instead of jumping the
// content in whole fixed-size steps, this glides it with a short easing
// animation, retargeting an in-flight glide on each new wheel notch
// (stop + new `to` restart from the CURRENT position, so rapid wheel
// motion stays continuous instead of stuttering).
//
// `anim` is a NumberAnimation owned by the caller (one per panel); `view`
// is whichever Flickable is currently live -- list or grid wrapper, both
// expose contentY/originY/contentHeight/height.
function scrollTo(anim, view, targetY) {
  if (!view) return
  var minY = view.originY
  var maxY = minY + Math.max(0, view.contentHeight - view.height)
  var y = Math.max(minY, Math.min(maxY, targetY))
  if (y === view.contentY) return
  anim.stop()
  anim.target = view
  anim.property = "contentY"
  anim.to = y
  anim.restart()
}