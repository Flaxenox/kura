pragma Singleton
import QtQuick 2.15

// Resolves code/dev/markup/config file icons from the vendored MIT-licensed
// Material Icon Theme pack (assets/material-icons/, with LICENSE.txt).
// Zero external dependencies; folders, media, archives, disc images, PDFs,
// SVGs, and fonts fall back to "" (Material Symbols Rounded glyph or thumbnail).
QtObject {
  id: root

  property bool ready: false
  property string _iconsDir: ""
  property var _defs: ({})
  property var _fileNames: ({})
  property var _fileExts: ({})

  readonly property var _skipIconNames: ({
    "image": true,
    "video": true,
    "audio": true,
    "zip": true,
    "pdf": true,
    "disc": true,
    "svg": true,
    "font": true
  })

  function _read(path) {
    try {
      var xhr = new XMLHttpRequest()
      xhr.open("GET", "file://" + path, false)
      xhr.send()
      return (xhr.status === 0 || xhr.status === 200) ? String(xhr.responseText || "") : ""
    } catch (e) {
      return ""
    }
  }

  function _load() {
    var base = Paths.resourceDir + "/assets/material-icons"
    var raw = _read(base + "/material-icons.json")
    if (!raw) return
    try {
      var data = JSON.parse(raw)
      root._iconsDir = base + "/icons/"
      root._defs = data.iconDefinitions || ({})
      root._fileNames = data.fileNames || ({})
      root._fileExts = data.fileExtensions || ({})
      root.ready = true
    } catch (e) {
      root.ready = false
    }
  }

  function _urlForIconName(iconName) {
    if (!iconName || root._skipIconNames[iconName]) return ""
    var def = root._defs[iconName]
    if (!def || !def.iconPath) return ""
    var rel = String(def.iconPath)
    var slash = rel.lastIndexOf("/")
    var file = slash >= 0 ? rel.substring(slash + 1) : rel
    if (!file) return ""
    return "file://" + root._iconsDir + file
  }

  // Returns a file:// URL to the matching Material Icon Theme SVG, or "" if none.
  function iconUrlFor(entry) {
    if (!root.ready || !entry || entry.type === "dir") return ""
    var name = String(entry.name || "").toLowerCase()
    if (!name) return ""

    // 1. Exact filename match (e.g. readme.md, cmakelists.txt, .gitignore)
    var iconName = root._fileNames[name]
    if (iconName) return _urlForIconName(iconName)

    // 2. Compound extensions (e.g. foo.test.ts -> test.ts, then ts)
    var dot = name.indexOf(".")
    while (dot >= 0 && dot < name.length - 1) {
      var ext = name.substring(dot + 1)
      iconName = root._fileExts[ext]
      if (iconName) return _urlForIconName(iconName)
      dot = name.indexOf(".", dot + 1)
    }

    return ""
  }

  Component.onCompleted: _load()
}
