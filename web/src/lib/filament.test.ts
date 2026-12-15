import { describe, expect, it } from 'vitest'
import { MOTION, backupCommand, bypassCommand, colorName, commentedSensors, gcodeText, namedSensor, normColor, printCommand, sameEdit, sensorCommand, sensorLabel, setSlotCommand, settingsCommand } from './filament'
import { baseFor, crc32, filamentPreset, presetFiles, presetName, zip } from './orca'

const slot = {
  material: 'pla', color: '#000', name: 'Bambu; PLA "Basic"', tube_length: 640, backup: 'auto', backup_tool: null, matches: [], backup_choices: [], sensor_choice: '', motion: '', motion_choice: '', moving: null, jam: false, margin: null, margin_mm: 50, bypass: false, sensor_found: '', motion_found: '',
  extruder: 'extruder1', nozzle: 0.4, sensor: 'filament_switch_sensor FS1', present: true, runout: false, remaining: null,
}

describe('slot commands', () => {
  it('keeps G-code comment characters and quotes out', () => {
    expect(gcodeText('a#b;c*d"e')).toBe('abcde')
    expect(setSlotCommand(1, slot)).toBe(
      'FM_SET_SLOT T=1 MATERIAL="PLA" COLOR="000000" NAME="Bambu PLA Basic"',
    )
    expect(bypassCommand(0, true)).toBe('FM_SET_SLOT T=0 BYPASS=1')
    expect(backupCommand(2, 'none')).toBe('FM_SET_SLOT T=2 BACKUP=NONE')
    expect(backupCommand(2, '1')).toBe('FM_SET_SLOT T=2 BACKUP=1')
  })
  it('sensors', () => {
    const found = [{ name: 'filament_switch_sensor FS1' }, { name: 'filament_motion_sensor FM2' }]
    expect(sensorCommand(1, { sensor_choice: found[0].name, motion_choice: 'none', tube_length: 640, margin: 80 })).toBe(
      'FM_SET_SLOT T=1 SENSOR="filament_switch_sensor FS1" MOTION="none" TUBE=640 MARGIN=80',
    )
    expect(sensorCommand(0, { sensor_choice: '', motion_choice: '', tube_length: 0, margin: '' })).toBe(
      'FM_SET_SLOT T=0 SENSOR="AUTO" MOTION="AUTO" TUBE=0 MARGIN=DEFAULT',
    )
    expect(namedSensor(1, found)).toBe(found[0].name)
    expect(namedSensor(2, found)).toBe('')
    expect(namedSensor(2, found, MOTION)).toBe(found[1].name)
    expect(found.map((s) => sensorLabel(s.name))).toEqual(['FS1 (runout)', 'FM2 (motion)'])
  })
  it('finds commented-out sensors', () => {
    const cfg = '[filament_switch_sensor FS0]\n#[[filament_motion_sensor FM0]\n# [filament_motion_sensor FM1]\n#switch_pin: PB9'
    expect(commentedSensors('nest.cfg', cfg)).toEqual([
      { name: 'filament_motion_sensor FM0', file: 'nest.cfg', line: 2 },
      { name: 'filament_motion_sensor FM1', file: 'nest.cfg', line: 3 },
    ])
  })
  it('settings', () => {
    expect(settingsCommand({ margin: 40, color_tolerance: 60, check_on_print: true, auto_remap: false, use_backup: true, on_jam: 'warn' })).toBe(
      'FM_SETTINGS MARGIN=40 COLOR_TOLERANCE=60 CHECK=1 AUTO_REMAP=0 USE_BACKUP=1 JAM=WARN',
    )
  })
  it('print commands', () => {
    expect(printCommand('a "b".gcode', null)).toBe('SDCARD_PRINT_FILE FILENAME="a b.gcode"')
    expect(printCommand('x.gcode', {})).toBe('SDCARD_PRINT_FILE FILENAME="x.gcode" FM_CONFIRM=1')
    expect(printCommand('x.gcode', { '1': 3, '2': 4 })).toBe('SDCARD_PRINT_FILE FILENAME="x.gcode" FM_CONFIRM=1 FM_MAP=1:3,2:4')
  })
  it('colour names match the printer', () => {
    expect(['FFFFFF', '000000', 'FF6A00', 'FF8000', '1E5AC8', ''].map(colorName)).toEqual([
      'White', 'Black', 'Orange', 'Orange', 'Blue', '',
    ])
  })
  it('colours', () => {
    expect(normColor('#ff8000ff')).toBe('FF8000')
    expect(normColor('nope')).toBe('')
  })
  it('edit comparison ignores case and #', () => {
    const a = { material: 'pla', color: '#ffffff', name: 'x ' }
    expect(sameEdit(a, { ...a, material: 'PLA', color: 'FFFFFF', name: 'x' })).toBe(true)
    expect(sameEdit(a, { ...a, name: 'y' })).toBe(false)
  })
})

describe('orca presets', () => {
  it('inherits a Generic preset', () => {
    expect(baseFor('PETG-CF')).toEqual({ inherits: 'Generic PETG-CF @System', exact: true })
    expect(baseFor('PLA-SILK')).toEqual({ inherits: 'Generic PLA @System', exact: false })
    expect(baseFor('WOOD')).toEqual({ inherits: 'Generic PLA @System', exact: false })
  })
  it('builds a preset', () => {
    const p = filamentPreset(1, { ...slot, material: 'PLA', color: '000000', name: 'Bambu PLA Basic' })
    expect(p.name).toBe('T1 Bambu PLA Basic (ToolConfig)')
    expect(p.inherits).toBe('Generic PLA @System')
    expect(p.filament_colour).toEqual(['#000000'])
    expect(p.filament_settings_id).toEqual([p.name])
  })
  it('file names are safe', () => {
    expect(presetName(0, { material: 'PLA', name: 'a/b:c' })).toBe('T0 a-b-c PLA (ToolConfig)')
  })
  it('skips empty slots', () => {
    expect(presetFiles({ '0': { ...slot, material: '' }, '1': slot }).map((f) => f.name)).toEqual([
      'T1 Bambu; PLA "Basic" (ToolConfig).json'.replace(/[\\/:*?"<>|]/g, '-'),
    ])
  })
  it('crc32 and zip', () => {
    expect(crc32(new TextEncoder().encode('123456789'))).toBe(0xcbf43926)
    const z = zip([{ name: 'a.json', text: '{}' }])
    expect(new DataView(z.buffer).getUint32(0, true)).toBe(0x04034b50)
    expect(new DataView(z.buffer).getUint32(z.length - 22, true)).toBe(0x06054b50)
  })
})
