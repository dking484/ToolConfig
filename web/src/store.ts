import { computed, reactive, shallowRef, watch } from 'vue'
import { Moonraker, type Status } from './lib/moonraker'
import { allMcus, buildTools, type ToolInfo } from './lib/tools'
import { toolsFromConfig } from './lib/configTools'
import { ConfigIndex } from './lib/configFiles'
import { resolveTheme, type ResolvedTheme } from './lib/mainsailTheme'
import type { FilamentStatus } from './lib/filament'

export const mr = new Moonraker(import.meta.env.VITE_MOONRAKER ?? '')
export const configIndex = new ConfigIndex(mr)

export interface LogLine {
  time: number
  text: string
  kind: 'cmd' | 'resp' | 'error'
}

export const state = reactive({
  connection: 'connecting' as 'connecting' | 'open' | 'closed',
  klippy: 'startup' as string,
  klippyMessage: '',
  log: [] as LogLine[],
  busy: '' as string, // label of the command currently running from this UI
  busySince: 0, // when it started (ms)
  pendingRestart: [] as string[], // config changes that need FIRMWARE_RESTART
  objects: [] as string[],
  dockTool: 0, // tool preselected on the Dock tab
  // Ask the alignment wizard to open at a given step for a tool (e.g. after a failed pickup)
  wizardEntry: null as null | { tool: number; step: 'failed' },
})

/** Jump to the Dock tab's wizard for `tool`, starting at the "what happened?" question. */
export function realign(tool: number) {
  state.dockTool = tool
  state.wizardEntry = { tool, step: 'failed' }
  location.hash = 'dock'
}

// Status is large and updates often: keep it shallow and swap the reference.
export const status = shallowRef<Status>({})

// "mcu 'EBBT4': Unable to connect": the board Klipper can't reach, '' if none
export const lostBoard = computed(() => state.klippyMessage.match(/mcu '([^']+)': Unable to connect/)?.[1] ?? '')
// While Klipper is down there is no status to build tools from: read them
// from the config files instead, so they can still be seen and edited.
export const configTools = shallowRef<ToolInfo[]>([])
export const tools = computed(() => (state.klippy === 'ready' ? buildTools(status.value) : configTools.value))
async function loadConfigTools() {
  try {
    await configIndex.load()
    configTools.value = toolsFromConfig(configIndex.files, configIndex.autosave, lostBoard.value)
  } catch {
    configTools.value = []
  }
}
watch(
  () => [state.connection, state.klippy, state.klippyMessage] as const,
  ([c, k]) => {
    if (c === 'open' && k !== 'ready' && k !== 'startup') loadConfigTools()
  },
)
export const mcus = computed(() => allMcus(status.value))
export const tc = computed(() => status.value.toolchanger ?? {})
export const safety = computed(() => status.value['gcode_macro _TC_SAFETY'] ?? null)
// A tool the sensors put on the gantry that the toolchanger hasn't selected
// (e.g. placed by hand after a dropoff). Picking up another tool then would
// carry it into a dock, so the page has to adopt or dock it first.
export const unadoptedTool = computed<number | null>(() => {
  const d = status.value.toolchanger_ui?.detected_tool
  const sel = tc.value.tool_number
  return typeof d === 'number' && d >= 0 && d !== sel ? d : null
})
// A probing/homing move is running: the active tool's Tap sensor then reads "docked"
export const probing = computed(() => !!status.value.toolchanger_ui?.probing)
export const homed = computed(() => status.value.toolhead?.homed_axes ?? '')
export const printState = computed(() => status.value.print_stats?.state ?? 'standby')
export const isPrinting = computed(() => ['printing', 'paused'].includes(printState.value))

// ---- filament manager ---------------------------------------------------------
/** null: Klipper runs a ToolConfig module from before the filament manager */
export const fm = computed<FilamentStatus | null>(() => (status.value.filament_manager as FilamentStatus | undefined) ?? null)
export const filamentOn = computed(() => !!fm.value?.settings.enabled && !fm.value.conflict)
export async function listGcodes(): Promise<{ path: string; modified: number; size: number }[]> {
  const files: { path: string; modified: number; size: number }[] = await mr.call('server.files.list', { root: 'gcodes' })
  return files.filter((f) => /\.(gcode|gco|g)$/i.test(f.path)).sort((a, b) => b.modified - a.modified)
}

function log(text: string, kind: LogLine['kind']) {
  state.log.push({ time: Date.now(), text, kind })
  if (state.log.length > 400) state.log.splice(0, state.log.length - 400)
}

mr.on('connection', async (c) => {
  state.connection = c
  if (c === 'open') {
    loadTheme()
    await init()
  }
})

// ---- Mainsail theme -----------------------------------------------------------
// Moonraker doesn't announce database changes, so re-read when the tab gets focus
// (e.g. coming back from Mainsail's settings) and once a minute.
export const theme = shallowRef<ResolvedTheme>(resolveTheme(null, null, []))
export async function loadTheme() {
  const [ui, config, files] = await Promise.all([
    mr.call('server.database.get_item', { namespace: 'mainsail', key: 'uiSettings' }).then((r) => r.value).catch(() => null),
    fetch('/config.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    listConfigDir('.theme'),
  ])
  const t = resolveTheme(ui, config, files)
  theme.value = t
  const root = document.documentElement
  root.dataset.theme = t.mode
  root.style.setProperty('--accent', t.primary)
  root.style.setProperty('--accent-2', t.primary)
  root.style.setProperty('--on-accent', t.onPrimary)
  root.style.setProperty('--logo', t.logoColor)
}
window.addEventListener('focus', () => {
  if (state.connection === 'open') loadTheme()
})
window.setInterval(() => {
  if (state.connection === 'open' && document.visibilityState === 'visible') loadTheme()
}, 60000)
mr.on('status', ({ full }) => {
  status.value = { ...full }
})
mr.on('gcode', (text) => log(text, text.startsWith('!!') ? 'error' : 'resp'))
mr.on('klippy', async (k) => {
  state.klippy = k
  if (k === 'ready') await init()
})

// Tool status fields that can be missing at first and set later (SET_TOOL_PARAMETER)
const TOOL_FIELDS = [
  'params_park_x', 'params_park_y', 'params_park_z', 'params_safe_y', 'params_close_y',
  'gcode_x_offset', 'gcode_y_offset', 'gcode_z_offset', 'params_path_speed',
  'params_input_shaper_type_x', 'params_input_shaper_freq_x', 'params_input_shaper_type_y', 'params_input_shaper_freq_y',
]

async function init() {
  try {
    const info = await mr.call('printer.info')
    state.klippy = info.state
    state.klippyMessage = info.state_message
    if (info.state !== 'ready') return
    const { objects } = await mr.call('printer.objects.list')
    state.objects = objects
    const want: Record<string, string[] | null> = {}
    const exact = ['webhooks', 'toolchanger', 'toolchanger_ui', 'filament_manager', 'tool_probe_endstop', 'gcode_macro _TC_SAFETY', 'toolhead', 'gcode_move', 'print_stats', 'pause_resume', 'idle_timeout', 'quad_gantry_level', 'heater_bed', 'virtual_sdcard']
    for (const o of objects as string[]) {
      if (
        exact.includes(o) ||
        o.startsWith('tool ') ||
        o.startsWith('extruder') ||
        o === 'mcu' ||
        o.startsWith('mcu ') ||
        /^gcode_macro T\d+$/.test(o)
      )
        want[o] = null
    }
    want.configfile = ['settings', 'save_config_pending', 'warnings']
    // Klipper fixes an all-fields subscription to the fields an object has
    // right now. A tool without a dock position in its file has no
    // params_park_* yet, so a dock recorded later would never reach the page:
    // name the fields explicitly, plus the ones that can appear later.
    const toolObjs = Object.keys(want).filter((o) => o.startsWith('tool '))
    if (toolObjs.length) {
      const now = (await mr.call('printer.objects.query', { objects: Object.fromEntries(toolObjs.map((o) => [o, null])) })).status
      for (const o of toolObjs) want[o] = [...new Set([...Object.keys(now[o] ?? {}), ...TOOL_FIELDS])]
    }
    await mr.subscribe(want)
    const hist = await mr.call('server.gcode_store', { count: 100 })
    state.log = hist.gcode_store.map((g: any) => ({
      time: g.time * 1000,
      text: g.message,
      kind: g.type === 'command' ? 'cmd' : g.message.startsWith('!!') ? 'error' : 'resp',
    }))
  } catch (e: any) {
    state.klippyMessage = e.message
  }
}

/** Run gcode from the UI; logs it and keeps one command at a time. */
export async function run(script: string, label = script) {
  log(script, 'cmd')
  state.busy = label
  state.busySince = Date.now()
  try {
    await mr.gcode(script)
    return true
  } catch (e: any) {
    // Klipper already printed "!! ..." to the console; keep the message for callers
    throw e
  } finally {
    state.busy = ''
  }
}

/** Like run() but swallow the error (it is visible in the log/banner). */
export async function tryRun(script: string, label = script) {
  try {
    return await run(script, label)
  } catch {
    return false
  }
}

// ---- "needs a tool on the gantry" guard -----------------------------------
// Homing Z and QGL probe with the tool's own probe. Check the probes right
// before running, and ask the user instead of failing halfway.
export interface ToolPrompt {
  label: string // what we were about to do, e.g. "Home all"
  script: string
  reason: 'none' | 'multiple'
  open: number[] // tool numbers whose probe reads open
}
export const toolPrompt = shallowRef<ToolPrompt | null>(null)

/** Fresh sensor read (not the cached status), returns tools on the gantry. */
export async function detectTools(): Promise<number[]> {
  await mr.gcode('TC_DETECT')
  const res = await mr.call('printer.objects.query', { objects: { toolchanger_ui: ['probes'] } })
  const q: Record<string, boolean> = res.status.toolchanger_ui?.probes ?? {}
  return Object.entries(q)
    .filter(([, docked]) => !docked)
    .map(([n]) => Number(n))
}

/**
 * Read the sensors; TC_DETECT also selects a tool that was put on the gantry
 * by hand (no motion). Returns the tool the toolchanger has selected
 * afterwards (-1 for none).
 */
export async function detectTool(): Promise<number> {
  try {
    await run('TC_DETECT', 'Detect tool')
    const s = (await mr.call('printer.objects.query', { objects: { toolchanger: ['tool_number'] } })).status
    return s.toolchanger?.tool_number ?? -1
  } catch {
    return -1 // the error is in the console
  }
}

/** Dock tool `n`, selecting it first if it was put on the gantry by hand. */
export async function dockTool(n: number) {
  const selected = tc.value.tool_number === n ? n : await detectTool()
  if (selected !== n) {
    log(`!! T${n} isn't the tool on the gantry, so it wasn't docked. Check the sensors (Detect tool).`, 'error')
    return false
  }
  return tryRun('UNSELECT_TOOL RESTORE_AXIS=', `Dock T${n}`)
}

/** Run `script` only if exactly one tool is on the gantry; otherwise ask. */
export async function runWithTool(script: string, label: string) {
  // Without tool sensors there is nothing to check
  if (status.value.toolchanger_ui?.sensors === 'none') return tryRun(script, label)
  log('TC_DETECT', 'cmd')
  state.busy = 'Checking for a tool on the gantry'
  let open: number[]
  try {
    open = await detectTools()
  } catch (e: any) {
    state.busy = ''
    log('!! ' + e.message, 'error')
    return false
  }
  state.busy = ''
  if (open.length === 1) return tryRun(script, label)
  toolPrompt.value = { label, script, reason: open.length ? 'multiple' : 'none', open }
  return false
}

// ---- tool config files: last change (for undo), disable / enable ------------
export const TOOLS_DIR = 'toolchanger/tools'
export const DISABLED_DIR = 'toolchanger/tools-disabled'

export type LastChange =
  | { kind: 'edit'; path: string; backupText: string; label: string; time: number }
  | { kind: 'create'; path: string; label: string; time: number }
  | { kind: 'disable' | 'enable'; from: string; to: string; label: string; time: number }

const LAST_KEY = 'toolconfig.lastChange'
function loadLast(): LastChange | null {
  try {
    return JSON.parse(localStorage.getItem(LAST_KEY) ?? 'null')
  } catch {
    return null
  }
}
export const lastChange = shallowRef<LastChange | null>(loadLast())
export function recordChange(c: LastChange) {
  lastChange.value = c
  try {
    localStorage.setItem(LAST_KEY, JSON.stringify(c))
  } catch {
    /* private window: undo just won't survive a reload */
  }
}
function clearLast() {
  lastChange.value = null
  try {
    localStorage.removeItem(LAST_KEY)
  } catch {
    /* ignore */
  }
}

async function ensureDir(path: string) {
  try {
    await mr.call('server.files.post_directory', { path: `config/${path}` })
  } catch {
    /* already exists */
  }
}
export async function moveConfigFile(from: string, to: string) {
  await ensureDir(to.slice(0, to.lastIndexOf('/')))
  await mr.call('server.files.move', { source: `config/${from}`, dest: `config/${to}` })
}
/** Move a disabled tool's file back into the tools folder (loaded at the next Klipper restart). Asks first; false if cancelled. */
export async function enableToolFile(path: string, label: string): Promise<boolean> {
  if (!confirm(`Enable ${label}?\n\nKlipper loads it after a restart. Its board must be connected, or Klipper won't start (you can undo).`)) return false
  const to = `${TOOLS_DIR}/${path.split('/').pop()}`
  await moveConfigFile(path, to)
  recordChange({ kind: 'enable', from: path, to, label: `Enable ${label}`, time: Date.now() })
  if (!state.pendingRestart.includes(`enable ${label}`)) state.pendingRestart.push(`enable ${label}`)
  return true
}
export async function listConfigDir(path: string): Promise<string[]> {
  try {
    const res = await mr.call('server.files.get_directory', { path: `config/${path}` })
    return (res.files ?? []).map((f: any) => f.filename as string)
  } catch {
    return []
  }
}

/** Put the files back the way they were before the last ToolConfig change, then restart Klipper. */
export async function undoLastChange() {
  const c = lastChange.value
  if (!c) return
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)
  if (c.kind === 'edit') await mr.upload('config', c.path, c.backupText)
  else if (c.kind === 'create') await moveConfigFile(c.path, `${DISABLED_DIR}/${c.path.split('/').pop()}.undone-${stamp}`)
  else await moveConfigFile(c.to, c.from)
  clearLast()
  state.pendingRestart = []
  await mr.call('printer.firmware_restart')
}

/**
 * Emergency stop through Moonraker's endpoint, which bypasses the G-code queue
 * (an M112 sent as G-code would wait behind a running command).
 */
export async function emergencyStop() {
  log('EMERGENCY STOP', 'cmd')
  try {
    await mr.call('printer.emergency_stop', undefined, 3000)
  } catch {
    // Older Moonraker / odd state: fall back to M112 (Klipper handles it out of band)
    await mr.gcode('M112').catch(() => undefined)
  }
}

export async function firmwareRestart() {
  state.pendingRestart = []
  await mr.call('printer.firmware_restart')
}

export function connect() {
  mr.connect()
  // While Klipper is down (error / restarting), keep its state and message current
  window.setInterval(async () => {
    if (state.connection !== 'open' || state.klippy === 'ready') return
    try {
      const info = await mr.call('printer.info', undefined, 3000)
      state.klippyMessage = info.state_message
      if (info.state === 'ready') await init()
      else state.klippy = info.state
    } catch {
      /* Moonraker busy; try again next tick */
    }
  }, 2500)
}
