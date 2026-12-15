// Types and helpers for the printer's filament_manager status, and the G-code
// commands that change it.

export interface Slot {
  material: string
  color: string // RRGGBB, '' = not set
  name: string
  tube_length: number
  /** 'auto' (a tool with the same filament), 'none' (pause) or a tool number
   *  the user chose, whose colour may differ. Klipper sets it back to 'auto'
   *  when the filament in either tool changes. */
  backup: string
  // live, from Klipper
  /** The tool that takes over on a runout, as things are now */
  backup_tool: number | null
  /** Loaded tools with the same filament, best first */
  matches: number[]
  matches_empty?: number[]
  /** Loaded tools that could take over if the colour doesn't matter */
  backup_choices: number[]
  /** '' (the sensor named after the tool), 'none' or a sensor's full name */
  sensor_choice: string
  /** Its filament motion sensor ('' none), and the choice like sensor_choice */
  motion: string
  motion_choice: string
  /** The motion sensor sees filament moving (null: no motion sensor) */
  moving: boolean | null
  /** Its filament looks stuck */
  jam: boolean
  /** mm kept back after a runout: its own, or null for the global one */
  margin: number | null
  margin_mm: number
  /** Its sensors are ignored: no runout or jam pauses */
  bypass: boolean
  /** Its sensors, also while bypassed ('' none) */
  sensor_found: string
  motion_found: string
  extruder: string
  nozzle: number | null
  sensor: string
  present: boolean | null
  runout: boolean
  remaining: number | null
}

export interface Want {
  material: string
  color: string
  nozzle: number | null
  temp: number
  name: string
}

export interface CheckRow {
  tool: number
  want: Want
  use: number
  problems: string[]
  own_problems: string[]
  /** No tool has this filament; use is a tool left over */
  guess?: boolean
}

export interface Check {
  file: string
  ok: boolean
  rows: CheckRow[]
  mapping: Record<string, number>
  used: number[]
  used_from: string
  printer: string
  note?: string
  time?: number
  unmatched?: number
  needs_mapping?: boolean
  /** A print was stopped by the check and waits for a choice */
  pending?: boolean
}

export interface Settings {
  margin: number
  color_tolerance: number
  check_on_print: boolean
  auto_remap: boolean
  use_backup: boolean
  on_jam: 'pause' | 'warn'
  enabled: boolean
}

export interface FilamentStatus {
  version: string
  /** Another add-on doing the same job is loaded: this one stays off */
  conflict: string
  sensors: { name: string; present: boolean }[]
  slots: Record<string, Slot>
  settings: Settings
  map: Record<string, number>
  print_active: boolean
  check: Check | null
  events: { time: number; text: string }[]
}

export type SlotEdit = Pick<Slot, 'material' | 'color' | 'name'>

// OrcaSlicer's filament types (the ones its Generic presets cover first)
export const MATERIALS = [
  'PLA', 'PLA-CF', 'PETG', 'PETG-CF', 'PCTG', 'ABS', 'ASA', 'TPU', 'PA', 'PA-CF',
  'PC', 'PP', 'PP-CF', 'PP-GF', 'PPA-CF', 'PPA-GF', 'PE', 'PE-CF', 'PVA', 'BVOH',
  'HIPS', 'PHA', 'EVA', 'SBS',
]

export function normColor(s: string | null | undefined): string {
  let c = (s ?? '').trim().replace(/^#/, '').toUpperCase()
  if (c.length === 8) c = c.slice(0, 6)
  if (c.length === 3) c = c.split('').map((x) => x + x).join('')
  return /^[0-9A-F]{6}$/.test(c) ? c : ''
}

export function normMaterial(s: string): string {
  return s.trim().toUpperCase().replace(/[\s_]+/g, '-')
}

/** Text G-code can carry inside a quoted parameter: no comment characters or quotes. */
export function gcodeText(s: string): string {
  return s.replace(/[#;*"\\\n\r]/g, '').trim().slice(0, 80)
}

export function setSlotCommand(tool: number, s: SlotEdit): string {
  const parts = [
    `FM_SET_SLOT T=${tool}`,
    `MATERIAL="${gcodeText(normMaterial(s.material))}"`,
    `COLOR="${normColor(s.color)}"`,
    `NAME="${gcodeText(s.name)}"`,
  ]
  return parts.join(' ')
}

export function bypassCommand(tool: number, on: boolean): string {
  return `FM_SET_SLOT T=${tool} BYPASS=${on ? 1 : 0}`
}

export function backupCommand(tool: number, backup: string): string {
  return `FM_SET_SLOT T=${tool} BACKUP=${backup.toUpperCase()}`
}

/** Where a tool's filament is sensed: the sensor and the tube after it. */
export interface SensorEdit {
  sensor_choice: string
  motion_choice: string
  tube_length: number
  /** null or '' = the global margin */
  margin: number | null | ''
}

export function sensorCommand(tool: number, e: SensorEdit): string {
  const m = e.margin === null || e.margin === '' ? 'DEFAULT' : Math.max(0, Number(e.margin) || 0)
  return (
    `FM_SET_SLOT T=${tool} SENSOR="${gcodeText(e.sensor_choice) || 'AUTO'}" MOTION="${gcodeText(e.motion_choice) || 'AUTO'}" ` +
    `TUBE=${Math.max(0, Number(e.tube_length) || 0)} MARGIN=${m}`
  )
}

export const SWITCH = 'filament_switch_sensor'
export const MOTION = 'filament_motion_sensor'

/** The sensor Klipper picks by itself: the one of that type whose name ends in the tool number. */
export function namedSensor(tool: number, sensors: { name: string }[], type = SWITCH): string {
  return sensors.find((s) => s.name.startsWith(type + ' ') && Number(s.name.match(/(\d+)$/)?.[1] ?? -1) === tool)?.name ?? ''
}

export interface OffSensor {
  name: string
  file: string
  line: number
}

/** Filament sensors whose section is commented out in a config file. */
export function commentedSensors(path: string, text: string): OffSensor[] {
  const out: OffSensor[] = []
  text.split(/\r?\n/).forEach((l, i) => {
    const m = l.match(/^\s*#+\s*\[+\s*(filament_(?:switch|motion)_sensor)\s+([^\]]+?)\s*\]/)
    if (m) out.push({ name: `${m[1]} ${m[2]}`, file: path, line: i + 1 })
  })
  return out
}

/** "filament_switch_sensor FS1" -> "FS1 (runout)" */
export function sensorLabel(full: string): string {
  const [type, ...name] = full.split(' ')
  return `${name.join(' ')} (${type === 'filament_motion_sensor' ? 'motion' : 'runout'})`
}

const rgb = (c: string) => [0, 2, 4].map((i) => parseInt(c.slice(i, i + 2), 16))

/** Straight RGB distance like the printer's, 0 when either isn't set. */
export function colorDistance(x: string, y: string): number {
  const [p, q] = [normColor(x), normColor(y)]
  if (!p || !q) return 0
  const [a, b] = [rgb(p), rgb(q)]
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])
}

// Same list as COLOR_NAMES in filament_manager.py
const COLOR_NAMES: [string, string][] = [
  ['Black', '000000'], ['Dark grey', '404040'], ['Grey', '808080'], ['Light grey', 'C0C0C0'],
  ['White', 'FFFFFF'], ['Red', 'E02020'], ['Dark red', '8B0000'], ['Pink', 'FF80C0'],
  ['Magenta', 'FF00FF'], ['Purple', '7030A0'], ['Orange', 'FF8000'], ['Yellow', 'FFE000'],
  ['Gold', 'D4A017'], ['Beige', 'E8D8B0'], ['Brown', '8B4513'], ['Lime', '90E000'],
  ['Green', '20A040'], ['Dark green', '006400'], ['Olive', '808000'], ['Teal', '008080'],
  ['Cyan', '00C8E0'], ['Light blue', '80C0FF'], ['Blue', '1E5AC8'], ['Navy', '000080'],
]

/** Nearest everyday name for a colour ('' when not set). */
export function colorName(c: string): string {
  const h = normColor(c)
  if (!h) return ''
  const [r1, g1, b1] = rgb(h)
  let best = ''
  let bestD = Infinity
  for (const [name, hex] of COLOR_NAMES) {
    const [r2, g2, b2] = rgb(hex)
    const rm = (r1 + r2) / 2
    const d = (2 + rm / 256) * (r1 - r2) ** 2 + 4 * (g1 - g2) ** 2 + (2 + (255 - rm) / 256) * (b1 - b2) ** 2
    if (d < bestD) [best, bestD] = [name, d]
  }
  return best
}

/** Can this slot print what the file wants? (blank slot fields don't block) */
export function slotFits(want: Want, s: Slot | undefined, tolerance: number): boolean {
  if (!s || s.present === false || s.runout) return false
  if (want.material && s.material && normMaterial(want.material) !== normMaterial(s.material)) return false
  if (want.color && s.color && colorDistance(want.color, s.color) > tolerance) return false
  return !(want.nozzle && s.nozzle && Math.abs(want.nozzle - s.nozzle) > 0.001)
}

export function settingsCommand(s: Omit<Settings, 'enabled'>): string {
  return (
    `FM_SETTINGS MARGIN=${Math.max(0, Number(s.margin) || 0)} ` +
    `COLOR_TOLERANCE=${Math.max(0, Number(s.color_tolerance) || 0)} ` +
    `CHECK=${s.check_on_print ? 1 : 0} AUTO_REMAP=${s.auto_remap ? 1 : 0} USE_BACKUP=${s.use_backup ? 1 : 0} JAM=${s.on_jam.toUpperCase()}`
  )
}

export function printCommand(file: string, mapping: Record<string, number> | null): string {
  const name = file.replace(/"/g, '')
  if (mapping === null) return `SDCARD_PRINT_FILE FILENAME="${name}"`
  const m = Object.entries(mapping)
    .map(([a, b]) => `${a}:${b}`)
    .join(',')
  return `SDCARD_PRINT_FILE FILENAME="${name}" FM_CONFIRM=1` + (m ? ` FM_MAP=${m}` : '')
}

export function editOf(s: Slot): SlotEdit {
  return {
    material: s.material,
    color: s.color,
    name: s.name,
  }
}

export function sameEdit(a: SlotEdit, b: SlotEdit): boolean {
  return (
    normMaterial(a.material) === normMaterial(b.material) &&
    normColor(a.color) === normColor(b.color) &&
    a.name.trim() === b.name.trim()
  )
}

/** Readable text color on a swatch. */
export function onColor(hex: string): string {
  const c = normColor(hex)
  if (!c) return 'var(--text)'
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(c.slice(i, i + 2), 16) / 255)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.55 ? '#111' : '#fff'
}

export function describe(s: Pick<Slot, 'material' | 'color' | 'name'>): string {
  return [s.material || 'Not set', s.name].filter(Boolean).join(' · ')
}

/** {"0": 2, "1": 0} -> "T0→T2, T1→T0" */
export function mapLabel(mapping: Record<string, number>): string {
  return Object.entries(mapping)
    .map(([a, b]) => `T${a}→T${b}`)
    .join(', ')
}
