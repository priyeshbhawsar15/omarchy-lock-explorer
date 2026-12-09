const { test } = require('node:test')
const assert = require('node:assert/strict')
const { isVideo } = require('../WallpaperSpan.js')

test('video backgrounds are recognised by extension, case-insensitively', () => {
  for (const path of ['/a/b.mp4', '/a/b.MKV', '/a/b.webm', '/a/b.mov', '/a/b.m4v'])
    assert.equal(isVideo(path), true, path)
})
test('stills and empty paths are not videos', () => {
  for (const path of ['/a/b.png', '/a/b.jpg', '/a/b.gif', '/a/mp4', '', null, undefined])
    assert.equal(isVideo(path), false, String(path))
})
