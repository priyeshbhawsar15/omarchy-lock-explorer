const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { feedActive } = require('../WallpaperSpan.js')

test('previews never connect to the lock feed', () => {
  assert.equal(feedActive({ feedLive: false, videoPlaying: true }), false)
  assert.equal(feedActive({ videoPlaying: true }), false)
  assert.equal(feedActive(null), false)
})
test('a locked screen with a video background shows the feed', () => {
  assert.equal(feedActive({ feedLive: true, videoPlaying: true }), true)
  assert.equal(feedActive({ feedLive: true }), true)
})
test('a powered-off or blanked screen lets go of the feed', () => {
  assert.equal(feedActive({ feedLive: true, videoPlaying: false }), false)
})

const root = path.join(__dirname, '..')
const read = (name) => fs.readFileSync(path.join(root, name), 'utf8')

test('the still and the feed are placed with the span viewport', () => {
  const wall = read('designs/Wallpaper.qml')
  for (const id of ['held', 'image']) {
    const block = wall.split(`id: ${id}`)[1].split('}')[0]
    assert.match(block, /width: parent\.width \* wall\.viewport\.width/, id)
    assert.match(block, /x: parent\.width \* wall\.viewport\.x/, id)
  }
  const feed = read('designs/SpanFeed.qml')
  assert.match(feed, /import Owe\.LockFeed/)
  assert.match(feed, /fillMode: LockFeed\.PreserveAspectCrop/)
  assert.match(feed, /width: parent\.width \* feed\.viewport\.width/)
  assert.match(feed, /clip: true/)
})
test('the feed sits above the still and below the dim and vignette', () => {
  const wall = read('designs/Wallpaper.qml')
  const effect = wall.indexOf('MultiEffect {')
  const feed = wall.indexOf('SpanFeed.qml')
  const vignette = wall.indexOf('visible: wall.vignette')
  assert.ok(effect > 0 && feed > effect && vignette > feed)
})
test('only the real lock surface turns the feed on, and unlock restores nothing', () => {
  const service = read('Service.qml')
  assert.match(service, /feedLive: root\.locked && root\.backgroundVideoPath\.length > 0/)
  assert.equal((service.match(/feedLive:/g) || []).length, 1)
  assert.doesNotMatch(service, /"wallpaper-controller", "restore"/)
  const host = read('LockHost.qml')
  assert.match(host, /it\.feedLive = Qt\.binding/)
})
