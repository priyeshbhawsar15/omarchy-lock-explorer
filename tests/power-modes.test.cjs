const { test } = require('node:test')
const assert = require('node:assert/strict')
const power = require('../DisplayPower.js')
const saved = { main: 'DP-6', sides: ['DP-5', 'DP-4'], mainTimeoutMs: 60000, sideTimeoutMs: 300000, mainTint: 60, sideTint: 90 }

test('only the three session power modes are accepted', () => {
  for (const mode of ['normal', 'off', 'sides-awake']) assert.equal(power.isPowerMode(mode), true)
  for (const mode of ['', 'Normal', 'both', 'wake', null, undefined, 1]) assert.equal(power.isPowerMode(mode), false)
})

test('normal mode keeps the saved settings untouched', () => {
  const settings = power.settings(saved)
  assert.deepEqual(power.withPowerMode(settings, 'normal'), settings)
  assert.deepEqual(power.withPowerMode(settings, 'unknown'), settings)
})

test('off mode powers both groups off without changing their timeouts', () => {
  const effective = power.withPowerMode(power.settings(saved), 'off')
  assert.equal(effective.mainTint, 100)
  assert.equal(effective.sideTint, 100)
  assert.equal(effective.mainTimeoutMs, 60000)
  assert.equal(effective.sideTimeoutMs, 300000)
  assert.deepEqual(effective.sides, ['DP-5', 'DP-4'])
})

test('sides-awake mode powers the main group off and never darkens the sides', () => {
  const effective = power.withPowerMode(power.settings(saved), 'sides-awake')
  assert.equal(effective.mainTint, 100)
  assert.equal(effective.sideTint, 0)
  for (const phase of ['wake', 'main', 'sides', 'both'])
    assert.equal(power.dimOverlayOpacity(effective, phase, 'DP-4', true), 0)
  assert.equal(power.dimOverlayOpacity(effective, 'both', 'DP-6', true), 1)
})

test('modes never mutate the saved settings object', () => {
  const settings = power.settings(saved)
  const before = JSON.stringify(settings)
  power.withPowerMode(settings, 'off')
  power.withPowerMode(settings, 'sides-awake')
  assert.equal(JSON.stringify(settings), before)
})

test('each mode starts from its own power phase', () => {
  assert.equal(power.powerModePhase('normal'), 'wake')
  assert.equal(power.powerModePhase('off'), 'both')
  assert.equal(power.powerModePhase('sides-awake'), 'main')
})

test('later deadlines cannot darken sides kept awake', () => {
  // The main deadline after activity, then the side deadline, end in "both";
  // with a 0% side tint that phase still leaves the sides lit.
  const effective = power.withPowerMode(power.settings(saved), 'sides-awake')
  const phase = power.expire(power.expire('wake', 'main'), 'sides')
  assert.equal(phase, 'both')
  assert.equal(power.dimOverlayOpacity(effective, phase, 'DP-5', true), 0)
})

const fs = require('node:fs')
const path = require('node:path')
const service = fs.readFileSync(path.join(__dirname, '..', 'Service.qml'), 'utf8')

test('both unlock paths clear the session power mode', () => {
  const finish = service.slice(service.indexOf('function finishUnlock()'))
  assert.match(finish.slice(0, finish.indexOf('runWake()')), /lockRequested = false\s+clearPowerMode\(\)/)
  assert.match(service, /if \(!locked && root\.lockRequested\) \{\s+root\.lockRequested = false\s+root\.clearPowerMode\(\)/)
})

test('a mode switch does not trigger the saved-settings re-arm', () => {
  assert.match(service, /displayPowerSettingsKey: JSON\.stringify\(\{ enabled: !!phasedPower, settings: savedDisplayPowerSettings \}\)/)
})

test('the side wake runs before the phase guard can return', () => {
  const flush = service.slice(service.indexOf('function flushPowerPhase(reconcile)'))
  assert.ok(flush.indexOf('if (sideWakePending)') < flush.indexOf('if (!next) return'))
})

test('the lock IPC exposes setPowerMode and reports the mode', () => {
  assert.match(service, /function setPowerMode\(mode: string\): string \{\s+return root\.setPowerMode\(mode\)/)
  assert.match(service, /powerMode: root\.powerMode,/)
})

test('modes keep link-dropping sides powered under black instead of off', () => {
  const effective = power.withPowerMode(power.settings({...saved, keepLinkMonitors: ['DP-5', 'DP-4']}), 'off')
  assert.deepEqual(effective.keepLinkMonitors, ['DP-5', 'DP-4'])
  assert.equal(power.dimOverlayOpacity(effective, 'both', 'DP-4', true), 1)
})
