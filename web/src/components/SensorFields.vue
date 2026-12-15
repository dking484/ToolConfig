<script setup lang="ts">
// A tool's filament sensor fields, inside its Edit page
import { computed } from 'vue'
import { fm } from '../store'
import { sensorLabel, type SensorEdit } from '../lib/filament'
import { autoText, listFor, missing, offSensors, watchOffSensors, type SensorKey } from '../sensorChoices'

const props = defineProps<{ tool: number; disabled?: boolean }>()
const edit = defineModel<SensorEdit>({ required: true })
watchOffSensors()

const global = computed(() => fm.value?.settings.margin ?? 0)
const tubeUsed = computed(() => edit.value.sensor_choice !== 'none')
const marginOf = computed(() => (edit.value.margin === '' || edit.value.margin === null ? global.value : Number(edit.value.margin)))
const keys: { key: SensorKey; label: string; none: string }[] = [
  { key: 'sensor_choice', label: 'Runout sensor', none: 'None (fed directly)' },
  { key: 'motion_choice', label: 'Motion sensor (jams)', none: 'None' },
]
</script>

<template>
  <div class="fields">
    <label v-for="k in keys" :key="k.key" class="field">
      <span>{{ k.label }} <span class="badge live" title="Applied immediately when saved, no restart">live</span></span>
      <select v-model="edit[k.key]" :disabled="disabled">
        <option value="">{{ autoText(props.tool, k.key) }}</option>
        <option v-for="s in listFor(k.key)" :key="s.name" :value="s.name">
          {{ sensorLabel(s.name) }}{{ k.key === 'sensor_choice' && !s.present ? ', empty now' : '' }}
        </option>
        <option v-if="missing(edit[k.key])" :value="edit[k.key]">{{ sensorLabel(edit[k.key]) }}, not in Klipper</option>
        <option v-for="s in offSensors" :key="s.file + s.line" disabled>{{ sensorLabel(s.name) }}: turned off in {{ s.file }}, line {{ s.line }}</option>
        <option value="none">{{ k.none }}</option>
      </select>
    </label>
    <label v-if="tubeUsed" class="field">
      <span>Tube length (mm) <span class="badge live">live</span></span>
      <input v-model.number="edit.tube_length" type="number" min="0" step="10" :disabled="disabled" />
      <small class="help">From the runout sensor to the extruder gears.</small>
    </label>
    <label v-if="tubeUsed" class="field">
      <span>Safety margin (mm) <span class="badge live">live</span></span>
      <input v-model.number="edit.margin" type="number" min="0" step="10" :placeholder="`${global} (all tools)`" :disabled="disabled" />
      <small class="help">Blank: the margin for all tools, in Settings.</small>
    </label>
  </div>
  <p v-if="tubeUsed && !edit.tube_length" class="warn-text">Tube length not set: a runout acts right away.</p>
  <p v-else-if="tubeUsed && edit.tube_length <= marginOf" class="warn-text">The tube isn't longer than the margin: a runout acts right away.</p>
  <p class="help">
    A motion sensor that stops while the runout sensor still sees filament means the filament is stuck. After a runout
    it's ignored until the tool is loaded again. Saved by the filament manager, not in this file.
  </p>
</template>

<style scoped>
.fields { display: grid; gap: 10px; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); }
.help { font-size: 11px; color: var(--muted); margin: 0; }
.badge { font-size: 10px; text-transform: uppercase; letter-spacing: .04em; margin-left: 4px; }
.badge.live { color: var(--ok); }
.warn-text { color: var(--warn); font-size: 12.5px; margin: 0; }
</style>
