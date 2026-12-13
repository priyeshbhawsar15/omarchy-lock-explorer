// Opt-in workaround for HDMI drivers that fail after locked display sleep.
function keepDisplaysOn(config, pluginId, screens) {
  var entries = config && Array.isArray(config.plugins) ? config.plugins : []
  var enabled = false
  for (var i = 0; i < entries.length; i++) {
    var entry = entries[i]
    if (entry && entry.id === pluginId && entry.keepDisplaysOnWithHdmi === true) enabled = true
  }
  if (!enabled) return false
  for (var j = 0; screens && j < screens.length; j++) {
    var screen = screens[j]
    if (screen && /^HDMI-A-[0-9]+$/.test(String(screen.name || ""))) return true
  }
  return false
}

function bounded(value, fallback, low, high) {
  var n = Number(value)
  return value === undefined || value === null || value === "" || !isFinite(n)
    ? fallback : Math.max(low, Math.min(high, Math.round(n)))
}

function settings(config) {
  config = config || {}
  var main = String(config.main || "DP-6")
  var legacyTint = bounded(Number(config.overlayOpacity) * 100, 90, 0, 100)
  return {
    main: main,
    sides: (Array.isArray(config.sides) ? config.sides : ["DP-5", "DP-4"])
      .filter(function(s) { return s && s !== main }),
    mainTimeoutMs: bounded(config.mainTimeoutMs, bounded(config.offMs, 60000, 1000, 3600000), 1000, 3600000),
    sideTimeoutMs: bounded(config.sideTimeoutMs, bounded(config.dimMs, 300000, 1000, 3600000), 1000, 3600000),
    mainTint: bounded(config.mainTint, 100, 0, 100),
    sideTint: bounded(config.sideTint, legacyTint, 0, 100),
    ddcPowerOffMonitors: Array.isArray(config.ddcPowerOffMonitors) ? config.ddcPowerOffMonitors : [],
    keepLinkMonitors: Array.isArray(config.keepLinkMonitors) ? config.keepLinkMonitors : [],
    disableMonitors: Array.isArray(config.disableMonitors) ? config.disableMonitors : []
  }
}

function updateSettings(config, field, value) {
  var timeout = field === "mainTimeoutMs" || field === "sideTimeoutMs"
  if (!timeout && field !== "mainTint" && field !== "sideTint") return null
  var text = String(value === undefined || value === null ? "" : value).trim()
  var number = Number(text)
  if (!text || !isFinite(number) || Math.round(number) !== number
      || number < (timeout ? 1000 : 0) || number > (timeout ? 3600000 : 100)) return null
  var next = {}
  for (var key in config) next[key] = config[key]
  next[field] = number
  return next
}

// Session-only modes a script can switch to while locked (cleared on unlock).
// They override the saved tints, never the saved settings or timeouts.
var POWER_MODES = ["normal", "off", "sides-awake"]

function isPowerMode(mode) {
  return typeof mode === "string" && POWER_MODES.indexOf(mode) >= 0
}

function withPowerMode(settings, mode) {
  if (mode !== "off" && mode !== "sides-awake") return settings
  var next = {}
  for (var key in settings) next[key] = settings[key]
  next.mainTint = 100
  next.sideTint = mode === "off" ? 100 : 0
  return next
}

// The phase a mode applies the moment it is chosen.
function powerModePhase(mode) {
  if (mode === "off") return "both"
  if (mode === "sides-awake") return "main"
  return "wake"
}

function expire(phase, group) {
  if (phase === "both" || (phase !== "wake" && phase !== group)) return "both"
  return group
}

function nextPhase(desired, applied, wakePending) {
  if (wakePending) return "wake"
  return desired === applied ? "" : desired
}

// Literal optical black, independent of the theme palette.
function dimOverlayOpacity(config, phase, monitor, locked) {
  if (!locked || !config) return 0
  // Compatibility for old callers; the current service uses independent phases.
  if (phase === "dim" && config.sideTint === undefined) {
    var sides = config.sides || ["DP-4", "DP-6"]
    if (monitor === String(config.main || "DP-5") || sides.indexOf(monitor) === -1) return 0
    var value = config.overlayOpacity === undefined ? 0.35 : Number(config.overlayOpacity)
    return isFinite(value) ? Math.max(0, Math.min(0.95, value)) : 0.35
  }
  var cfg = settings(config)
  if (monitor === cfg.main && (phase === "main" || phase === "both")) return cfg.mainTint / 100
  if (cfg.sides.indexOf(monitor) >= 0 && (phase === "sides" || phase === "both" || phase === "dim")) return cfg.sideTint / 100
  return 0
}

// Names of the outputs `hyprctl monitors -j` reports as enabled but powered
// off. Read after a wake, a name here is a panel the wake did not bring back.
function darkOutputs(text) {
  var monitors
  try {
    monitors = JSON.parse(String(text || ""))
  } catch (e) {
    return []
  }
  if (!Array.isArray(monitors)) return []
  var dark = []
  for (var i = 0; i < monitors.length; i++) {
    var monitor = monitors[i]
    if (!monitor || monitor.disabled === true || monitor.dpmsStatus !== false) continue
    var name = String(monitor.name || "")
    if (/^[A-Za-z0-9_.-]{1,64}$/.test(name)) dark.push(name)
  }
  return dark
}

if (typeof module !== "undefined") module.exports = {
  keepDisplaysOn: keepDisplaysOn,
  dimOverlayOpacity: dimOverlayOpacity,
  settings: settings,
  updateSettings: updateSettings,
  isPowerMode: isPowerMode,
  withPowerMode: withPowerMode,
  powerModePhase: powerModePhase,
  expire: expire,
  nextPhase: nextPhase,
  darkOutputs: darkOutputs
}
