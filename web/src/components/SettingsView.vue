<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { filamentOn, fm, isPrinting, run, state } from '../store'
import { settingsCommand, type Settings } from '../lib/filament'

interface Draft {
  settings: Settings
}
function fromPrinter(): Draft | null {
  return fm.value ? { settings: { ...fm.value.settings } } : null
}
const saved = computed(() => JSON.stringify(fromPrinter()))
const edit = ref<Draft | null>(fromPrinter())
const dirty = computed(() => !!edit.value && JSON.stringify(edit.value) !== saved.value)
// Follow changes made elsewhere unless something here isn't saved yet
watch(saved, (_, old) => {
  if (JSON.stringify(edit.value) === old) edit.value = fromPrinter()
})
const error = ref('')

async function send(script: string, label: string) {
  error.value = ''
  try {
    await run(script, label)
  } catch (e: any) {
    error.value = e.message
  }
}
async function toggle(e: Event) {
  const el = e.target as HTMLInputElement
  const on = el.checked
  await send(`FM_SETTINGS ENABLE=${on ? 1 : 0}`, `Turning the filament manager ${on ? 'on' : 'off'}`)
  if (error.value) el.checked = !on
  else edit.value = fromPrinter()
}
async function save() {
  if (edit.value) await send(settingsCommand(edit.value.settings), 'Saving settings')
}
function revert() {
  edit.value = fromPrinter()
  error.value = ''
}

const tools = computed(() => Object.keys(fm.value?.slots ?? {}).map(Number).sort((a, b) => a - b))

const testTool = ref(0)
async function test(empty: boolean, motion = false) {
  const what = motion ? 'its filament stopped moving really pauses the print' : 'ran out really starts its countdown and switch'
  if (empty && isPrinting.value && !confirm(`A print is running. Acting as if T${testTool.value} ${what}. Go on?`)) return
  await send(`FM_TEST_RUNOUT T=${testTool.value}${motion ? ' SENSOR=MOTION' : ''}${empty ? '' : ' EMPTY=0'}`, motion ? 'Testing a jam' : 'Testing a runout')
}
const testHasMotion = computed(() => !!fm.value?.slots[String(testTool.value)]?.motion)
</script>

<template>
  <div class="stack">
    <section class="panel">
      <div class="panel-head"><h2 class="grow">Filament manager</h2></div>
      <div class="panel-body stack">
        <div v-if="!fm" class="callout info">
          <template v-if="state.klippy === 'ready'">Klipper is still running ToolConfig's module from before this feature. Update ToolConfig on the printer and restart Klipper.</template>
          <template v-else>Waiting for Klipper.</template>
        </div>
        <template v-else>
          <div v-if="fm.conflict" class="callout warn">
            The separate ToolSlots add-on ([{{ fm.conflict }}]) is loaded and does the same job, so this one stays off.
            Remove it from your config and restart Klipper; what you set there is carried over.
          </div>
          <label class="check">
            <input type="checkbox" :checked="filamentOn" :disabled="!!fm.conflict || isPrinting || !!state.busy" @change="toggle" />
            <b>Use the filament manager</b>
          </label>
          <p class="muted m0">
            Tracks what's loaded in each tool. When a tool runs out it keeps printing until the filament in its tube is
            used up, then a tool with the same filament takes over or the print pauses. While this is off, ToolConfig
            leaves your filament sensors alone and their own <code>runout_gcode</code> applies.
            <template v-if="isPrinting"> It can't be switched during a print.</template>
          </p>
        </template>
        <div v-if="error" class="callout err">{{ error }}</div>
      </div>
    </section>

    <template v-if="fm && filamentOn && edit">
      <section class="panel">
        <div class="panel-head"><h2>When something happens</h2></div>
        <div class="panel-body stack">
          <p class="muted m0">Each tool's sensors, tube length and margin are on its card on the Tools tab.</p>
          <label class="field narrow">
            Safety margin for every tool (mm)
            <input v-model.number="edit.settings.margin" type="number" min="0" step="10" />
            <span>Stop using a tool this far before the filament's end reaches the extruder gears. A tool can have its own.</span>
          </label>
          <label class="field narrow">
            Filament used up
            <select v-model="edit.settings.use_backup">
              <option :value="true">Switch to a matching tool, else pause</option>
              <option :value="false">Always pause</option>
            </select>
            <span>Matching means the same material, colour and nozzle size. You can pick another tool yourself on the Filament tab.</span>
          </label>
          <label class="field narrow">
            Filament stuck (motion sensor stopped)
            <select v-model="edit.settings.on_jam">
              <option value="pause">Pause right away</option>
              <option value="warn">Warn only</option>
            </select>
          </label>
          <label class="check"><input v-model="edit.settings.check_on_print" type="checkbox" /> Check the filament before every print (Mainsail shows a prompt on a mismatch)</label>
          <label class="check"><input v-model="edit.settings.auto_remap" type="checkbox" /> When every filament is in some tool, use those tools without asking</label>
          <label class="field narrow">
            Colour tolerance (0 to 441)
            <input v-model.number="edit.settings.color_tolerance" type="number" min="0" max="441" step="5" />
            <span>How far apart two colours may be and still count as the same. At 60, black matches #1A1A1A but not #333333.</span>
          </label>
        </div>
      </section>

      <div class="row">
        <button class="primary" :disabled="!dirty || !!state.busy" @click="save">Save</button>
        <button :disabled="!dirty" @click="revert">Revert</button>
        <span v-if="dirty" class="warn-text">Not saved yet</span>
      </div>

      <section class="panel">
        <div class="panel-head"><h2>Try a runout or jam</h2></div>
        <div class="panel-body stack">
          <p class="muted m0">
            Acts as if a tool's sensor went empty, without touching the filament. Outside a print it only marks the tool
            empty. During a print the countdown starts for real and the switch or pause happens.
          </p>
          <div class="row">
            <select v-model.number="testTool">
              <option v-for="n in tools" :key="n" :value="n">T{{ n }}</option>
            </select>
            <button :disabled="!!state.busy" @click="test(true)">Sensor empty</button>
            <button :disabled="!!state.busy" @click="test(false)">Sensor loaded again</button>
            <button v-if="testHasMotion" :disabled="!!state.busy" @click="test(true, true)">Filament stuck</button>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.m0 { margin: 0; }
.narrow { max-width: 420px; }
.num { width: 80px; }
td { white-space: nowrap; }
.small { font-size: 12px; }
label.check { display: flex; align-items: center; gap: 8px; }
.warn-text { color: var(--warn); font-size: 12.5px; }
</style>
