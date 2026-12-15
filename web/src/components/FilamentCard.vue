<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { fm, run, state } from '../store'
import { MATERIALS, backupCommand, bypassCommand, colorName, editOf, normColor, onColor, sameEdit, setSlotCommand, type Slot, type SlotEdit } from '../lib/filament'

const props = defineProps<{
  tool: number
  slotData: Slot
  active: boolean
  printsFor: number[]
  remappedTo?: number
}>()

const editing = ref(false)
const edit = ref<SlotEdit>(editOf(props.slotData))
const saved = computed(() => editOf(props.slotData))
const dirty = computed(() => !sameEdit(edit.value, saved.value))
const error = ref('')
// Follow changes made elsewhere (console, another browser) unless editing
watch(saved, (s, old) => {
  if (!old || !editing.value || sameEdit(edit.value, old)) edit.value = { ...s }
})

const shown = computed(() => (editing.value ? edit.value : saved.value))
const hex = computed(() => normColor(shown.value.color))
// Header text: what's loaded, or why nothing is shown
const title = computed(() => {
  const what = [colorName(hex.value), shown.value.material].filter(Boolean).join(' ')
  if (what || shown.value.name.trim()) return what || shown.value.name
  // Nothing set: an empty sensor means the tool is empty
  if (props.slotData.present === false && !props.slotData.bypass) return 'Tool empty'
  return 'No filament information provided'
})
const nothingSet = computed(() => !props.slotData.material && !props.slotData.color && !props.slotData.name)
const picker = computed({
  get: () => '#' + (hex.value || '808080'),
  set: (v: string) => (edit.value.color = normColor(v)),
})

const sensor = computed(() => {
  const s = props.slotData
  if (s.bypass) return { cls: 'warn', text: 'Sensor bypassed: no pauses' }
  if (!s.sensor) return { cls: '', text: s.sensor_choice === 'none' ? 'Fed directly, no sensor' : 'No sensor' }
  if (s.present === false) return { cls: 'err', text: 'Runout sensor: empty' }
  return { cls: 'ok', text: 'Runout sensor: loaded' }
})
const shortSensor = computed(() => props.slotData.sensor.split(' ').pop())
const motion = computed(() => {
  const s = props.slotData
  if (!s.motion) return null
  const name = s.motion.split(' ').pop()
  if (s.jam) return { cls: 'err', text: `Stuck (${name})` }
  // Only meaningful while this tool extrudes
  return { cls: s.moving ? 'ok' : '', text: `Motion ${name}: ${s.moving ? 'moving' : 'still'}` }
})

const margin = computed(() => props.slotData.margin_mm)
// What the tool may still use after a runout, for the bar
const budget = computed(() => Math.max(props.slotData.tube_length - margin.value, 1))
const countdown = computed(() => {
  const s = props.slotData
  if (!s.runout || s.remaining === null) return null
  return { width: Math.min(100, (s.remaining / budget.value) * 100) + '%', mm: s.remaining }
})

const label = (n: number) => {
  const s = fm.value?.slots[String(n)]
  return `T${n} ${[colorName(s?.color ?? ''), s?.material].filter(Boolean).join(' ')}`
}
// Tools the user may pick: matching ones, then other colours, then whatever
// is chosen now but can't take over at the moment
const choices = computed(() => {
  const s = props.slotData
  const out = s.backup_choices.map((n) => ({ value: String(n), text: label(n) + (s.matches.includes(n) ? '' : ' (different colour)') }))
  if (/^\d+$/.test(s.backup) && !s.backup_choices.includes(Number(s.backup)))
    out.push({ value: s.backup, text: `${label(Number(s.backup))} (can't take over now)` })
  return out
})
// What happens on a runout with the automatic choice, in words
const autoText = computed(() => {
  const s = props.slotData
  if (s.matches.length) return `Same filament: ${label(s.matches[0])} takes over`
  const empty = s.matches_empty ?? []
  if (empty.length) return `Same filament: ${empty.map((n) => 'T' + n).join(', ')} (reads empty), so it pauses`
  if (!s.material && !s.color) return 'Set this tool\'s filament to find a backup: pauses'
  return 'No other tool has this filament: pauses'
})
// Spelled out under the select
const outcome = computed(() => {
  const s = props.slotData
  if (!fm.value?.settings.use_backup || s.backup === 'none' || s.backup_tool === null) return `If T${props.tool} runs out, the print pauses.`
  return `If T${props.tool} runs out, ${label(s.backup_tool)} takes over.`
})
const otherColor = computed(() => {
  const b = props.slotData.backup_tool
  return b !== null && !props.slotData.matches.includes(b)
})

async function send(script: string, what: string) {
  error.value = ''
  try {
    await run(script, what)
    return true
  } catch (e: any) {
    error.value = e.message
    return false
  }
}
async function save() {
  if (!dirty.value || (await send(setSlotCommand(props.tool, edit.value), `Saving T${props.tool}`))) editing.value = false
}
function cancel() {
  edit.value = { ...saved.value }
  editing.value = false
  error.value = ''
}
async function setBackup(e: Event) {
  const el = e.target as HTMLSelectElement
  if (!(await send(backupCommand(props.tool, el.value), `Saving T${props.tool}'s backup`))) el.value = props.slotData.backup
}
// A sensor to bypass: one is picked, or bypassed now
const hasSensor = computed(() => !!(props.slotData.sensor_found || props.slotData.motion_found))
async function setBypass(e: Event) {
  const el = e.target as HTMLInputElement
  if (!(await send(bypassCommand(props.tool, el.checked), `T${props.tool} sensor ${el.checked ? 'bypassed' : 'back on'}`))) el.checked = props.slotData.bypass
}
const hasFilament = computed(() => !!(props.slotData.material || props.slotData.color || props.slotData.name))
async function clear() {
  if (!confirm(`Clear the filament set for T${props.tool}?`)) return
  if (await send(`FM_SET_SLOT T=${props.tool} CLEAR=1`, `Clearing T${props.tool}`)) editing.value = false
}
</script>

<template>
  <section class="panel card" :class="{ active }">
    <div class="swatch" :style="{ background: hex ? '#' + hex : 'var(--panel-2)', color: onColor(hex) }">
      <span class="tool">T{{ tool }}</span>
      <span class="what">{{ title }}</span>
      <span class="grow" />
      <span v-if="active" class="tag">on gantry</span>
    </div>
    <div class="panel-body stack">
      <div class="row">
        <span class="pill" :class="sensor.cls" :title="slotData.sensor"><span class="dot" />{{ sensor.text }}<span v-if="shortSensor" class="muted">&nbsp;{{ shortSensor }}</span></span>
        <span v-if="motion" class="pill" :class="motion.cls" :title="slotData.motion"><span class="dot" />{{ motion.text }}</span>
        <span v-for="l in printsFor" :key="l" class="pill info"><span class="dot" />prints G-code T{{ l }}</span>
        <span v-if="remappedTo !== undefined" class="pill"><span class="dot" />its G-code goes to T{{ remappedTo }}</span>
      </div>

      <div v-if="countdown" class="count">
        <div class="bar"><div :style="{ width: countdown.width }" /></div>
        <span>{{ countdown.mm > 0 ? `${countdown.mm} mm left` : 'Used up' }}, {{ margin }} mm margin kept</span>
      </div>
      <div v-else-if="slotData.runout" class="warn-text">Ran out</div>

      <template v-if="!editing">
        <div class="facts">
          <span v-if="!nothingSet">{{ slotData.name || 'No brand set' }}</span>
          <span class="muted">{{ slotData.nozzle ?? '?' }} mm nozzle</span>
        </div>
        <!-- Without a sensor a runout is never noticed -->
        <label v-if="slotData.sensor" class="field">
          When it runs out, use
          <select :value="slotData.backup" :disabled="!!state.busy || !fm?.settings.use_backup" @change="setBackup">
            <option value="auto">{{ autoText }}</option>
            <option v-for="c in choices" :key="c.value" :value="c.value">{{ c.text }}</option>
            <option value="none">No backup, pause the print</option>
          </select>
          <span class="hint">{{ outcome }}</span>
          <span v-if="!fm?.settings.use_backup" class="hint">Settings say to always pause.</span>
          <span v-else-if="otherColor" class="hint warn-text">You picked a different colour. It goes back to matching filament when either spool changes.</span>
        </label>
        <label v-if="hasSensor" class="check" :title="[slotData.sensor_found, slotData.motion_found].filter(Boolean).join(', ')">
          <input type="checkbox" :checked="slotData.bypass" :disabled="!!state.busy" @change="setBypass" />
          Bypass filament sensor
        </label>
        <span v-if="slotData.bypass" class="hint warn-text">T{{ tool }} never pauses for a runout or jam, and its filament isn't tracked.</span>
        <div class="row">
          <button :disabled="!!state.busy" @click="editing = true">Edit filament</button>
          <button :disabled="!!state.busy || !hasFilament" title="Clear what's set as loaded (sensors and tube stay)" @click="clear">Clear</button>
        </div>
      </template>

      <template v-else>
        <div class="grid two">
          <label class="field">
            Material
            <input v-model="edit.material" list="fm-materials" placeholder="PLA" />
          </label>
          <label class="field">
            Colour
            <span class="row nowrap">
              <input v-model="picker" type="color" class="color" />
              <input v-model="edit.color" class="mono grow hex" placeholder="RRGGBB" maxlength="7" />
            </span>
          </label>
          <label class="field span2">
            Brand / name
            <input v-model="edit.name" placeholder="e.g. Bambu PLA Basic" />
          </label>
        </div>
        <div class="row">
          <button class="primary" :disabled="!!state.busy" @click="save">Save</button>
          <button @click="cancel">Cancel</button>
        </div>
      </template>
      <div v-if="error" class="callout err">{{ error }}</div>
    </div>
    <datalist id="fm-materials">
      <option v-for="m in MATERIALS" :key="m" :value="m" />
    </datalist>
  </section>
</template>

<style scoped>
.card { overflow: hidden; }
.card.active { border-color: var(--accent); }
.swatch { display: flex; align-items: center; gap: 10px; padding: 14px; min-height: 58px; border-bottom: 1px solid var(--border); }
.tool { font-size: 22px; font-weight: 700; }
.what { font-weight: 600; }
.tag { font-size: 11.5px; padding: 1px 8px; border-radius: 999px; border: 1px solid currentColor; }
.facts { display: flex; flex-direction: column; gap: 2px; }
.count { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; }
.bar { height: 8px; background: var(--panel-2); border-radius: 4px; overflow: hidden; }
.bar div { height: 100%; background: var(--warn); transition: width .3s; }
.grid.two { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
.grid.two > .field { min-width: 0; }
.span2 { grid-column: span 2; }
.hint { font-size: 11.5px; }
.warn-text { color: var(--warn); }
.color { width: 38px; height: 32px; padding: 2px; flex: none; }
.hex { min-width: 0; }
label.check { display: flex; align-items: center; gap: 8px; }
.nowrap { flex-wrap: nowrap; }
</style>
