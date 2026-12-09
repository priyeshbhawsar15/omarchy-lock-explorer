import QtQuick
import Owe.LockFeed

// OWE's lock feed (the desktop's video, decoded once by OWE) laid out over
// this screen's span group and cropped to this screen, the way OWE crops the
// desktop: the group's picture covers the group's bounding box. Outside a
// group the viewport is the whole screen. Kept in its own file and loaded by
// URL, so designs still build without the Owe.LockFeed module.
Item {
  id: feed

  property var lock: null
  property var viewport: ({ width: 1, height: 1, x: 0, y: 0 })
  property bool active: false

  anchors.fill: parent
  clip: true

  LockFeed {
    width: parent.width * feed.viewport.width
    height: parent.height * feed.viewport.height
    x: parent.width * feed.viewport.x
    y: parent.height * feed.viewport.y
    fillMode: LockFeed.PreserveAspectCrop
    active: feed.active
  }
}
