// What the filament sensor dropdowns offer: the sensors Klipper has, and the
// ones commented out in the config files (shown greyed, with where they are).
import { ref, watch } from 'vue'
import { configIndex, filamentOn, fm, state } from './store'
import { MOTION, SWITCH, commentedSensors, namedSensor, sensorLabel, type OffSensor } from './lib/filament'

export type SensorKey = 'sensor_choice' | 'motion_choice'
export const typeOf = (key: SensorKey) => (key === 'sensor_choice' ? SWITCH : MOTION)

/** Sensors Klipper has, the key's own type first (the other type can be picked too). */
export function listFor(key: SensorKey) {
  const own = (s: { name: string }) => Number(s.name.startsWith(typeOf(key) + ' '))
  return [...(fm.value?.sensors ?? [])].sort((a, b) => own(b) - own(a) || a.name.localeCompare(b.name))
}

export function autoText(tool: number, key: SensorKey) {
  const s = namedSensor(tool, fm.value?.sensors ?? [], typeOf(key))
  return s ? `By name: ${sensorLabel(s)}` : 'By name: none found'
}

/** A chosen sensor Klipper doesn't have (removed from the config since). */
export function missing(choice: string | undefined) {
  return !!choice && choice !== 'none' && !fm.value?.sensors.some((s) => s.name === choice)
}

export const offSensors = ref<OffSensor[]>([])
let watching = false
/** Start reading the config files for commented-out sensors (once). */
export function watchOffSensors() {
  if (watching) return
  watching = true
  watch(
    () => [state.klippy, filamentOn.value] as const,
    async ([k, on]) => {
      if (k !== 'ready' || !on) return
      try {
        await configIndex.ensureFresh()
        const live = new Set(fm.value?.sensors.map((s) => s.name))
        offSensors.value = configIndex.files.flatMap((f) => commentedSensors(f.path, f.text)).filter((s) => !live.has(s.name))
      } catch {
        offSensors.value = []
      }
    },
    { immediate: true },
  )
}
