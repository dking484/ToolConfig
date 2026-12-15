// OrcaSlicer filament presets made from the slots, so the slicer's filament
// list can be set to what is loaded: File > Import > Import Configs.
import { normColor, normMaterial, type Slot } from './filament'

// Orca's built-in "Generic <type> @System" presets (OrcaFilamentLibrary)
const GENERIC = new Set([
  'ABS', 'ASA', 'BVOH', 'COPE', 'EVA', 'HIPS', 'PA', 'PA-CF', 'PC', 'PCTG', 'PE', 'PE-CF',
  'PETG', 'PETG-CF', 'PHA', 'PLA', 'PLA-CF', 'PP', 'PP-CF', 'PP-GF', 'PPA-CF', 'PPA-GF',
  'PVA', 'SBS', 'TPU',
])

export function baseFor(material: string): { inherits: string; exact: boolean } {
  const m = normMaterial(material)
  if (GENERIC.has(m)) return { inherits: `Generic ${m === 'COPE' ? 'CoPE' : m} @System`, exact: true }
  // PLA+ / PLA-SILK / ... -> the family's preset
  const family = [...GENERIC].find((g) => m.startsWith(g + '-') || m.startsWith(g + '+'))
  return { inherits: `Generic ${family ?? 'PLA'} @System`, exact: false }
}

export function presetName(tool: number, s: Pick<Slot, 'material' | 'name'>): string {
  const mat = normMaterial(s.material)
  const named = mat && normMaterial(s.name).split('-').includes(mat)
  const what = [s.name, named ? '' : mat].filter(Boolean).join(' ')
  return `T${tool} ${what || 'filament'} (ToolConfig)`.replace(/[\\/:*?"<>|]/g, '-')
}

export function filamentPreset(tool: number, s: Slot): Record<string, unknown> {
  const name = presetName(tool, s)
  const { inherits } = baseFor(s.material)
  const p: Record<string, unknown> = {
    type: 'filament',
    name,
    inherits,
    from: 'User',
    instantiation: 'true',
    filament_settings_id: [name],
    filament_type: [normMaterial(s.material) || 'PLA'],
    compatible_printers: [],
  }
  const c = normColor(s.color)
  if (c) p.filament_colour = ['#' + c]
  if (s.name) p.filament_vendor = [s.name.split(' ')[0]]
  return p
}

export function presetFiles(slots: Record<string, Slot>): { name: string; text: string }[] {
  return Object.entries(slots)
    .filter(([, s]) => s.material)
    .map(([n, s]) => {
      const preset = filamentPreset(Number(n), s)
      return { name: `${preset.name}.json`, text: JSON.stringify(preset, null, 4) + '\n' }
    })
}

// ---- tiny zip writer (stored, no compression) -------------------------------

const CRC_TABLE = (() => {
  const t = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    t[n] = c >>> 0
  }
  return t
})()

export function crc32(data: Uint8Array): number {
  let c = 0xffffffff
  for (const b of data) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

export function zip(files: { name: string; text: string }[]): Uint8Array {
  const enc = new TextEncoder()
  const locals: Uint8Array[] = []
  const centrals: Uint8Array[] = []
  let offset = 0
  for (const f of files) {
    const name = enc.encode(f.name)
    const data = enc.encode(f.text)
    const crc = crc32(data)
    const local = new Uint8Array(30 + name.length + data.length)
    const lv = new DataView(local.buffer)
    lv.setUint32(0, 0x04034b50, true)
    lv.setUint16(4, 20, true)
    lv.setUint16(6, 0x0800, true) // UTF-8 names
    lv.setUint16(8, 0, true) // stored
    lv.setUint32(14, crc, true)
    lv.setUint32(18, data.length, true)
    lv.setUint32(22, data.length, true)
    lv.setUint16(26, name.length, true)
    local.set(name, 30)
    local.set(data, 30 + name.length)
    const central = new Uint8Array(46 + name.length)
    const cv = new DataView(central.buffer)
    cv.setUint32(0, 0x02014b50, true)
    cv.setUint16(4, 20, true)
    cv.setUint16(6, 20, true)
    cv.setUint16(8, 0x0800, true)
    cv.setUint32(16, crc, true)
    cv.setUint32(20, data.length, true)
    cv.setUint32(24, data.length, true)
    cv.setUint16(28, name.length, true)
    cv.setUint32(42, offset, true)
    central.set(name, 46)
    locals.push(local)
    centrals.push(central)
    offset += local.length
  }
  const centralSize = centrals.reduce((a, c) => a + c.length, 0)
  const end = new Uint8Array(22)
  const ev = new DataView(end.buffer)
  ev.setUint32(0, 0x06054b50, true)
  ev.setUint16(8, files.length, true)
  ev.setUint16(10, files.length, true)
  ev.setUint32(12, centralSize, true)
  ev.setUint32(16, offset, true)
  const out = new Uint8Array(offset + centralSize + 22)
  let p = 0
  for (const part of [...locals, ...centrals, end]) {
    out.set(part, p)
    p += part.length
  }
  return out
}

export function download(name: string, data: Uint8Array | string, type: string) {
  const blob = new Blob([data as BlobPart], { type })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
