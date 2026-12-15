<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { listGcodes, printState, run, state, fm } from '../store'
import { colorName, mapLabel as labelOf, normColor, onColor, printCommand, slotFits, type Check, type CheckRow } from '../lib/filament'
import FilamentMapper from './FilamentMapper.vue'

const files = ref<{ path: string; modified: number; size: number }[]>([])
const file = ref('')
const error = ref('')
const checking = ref(false)

// Once Moonraker's socket is open (on a page load it isn't yet)
watch(() => state.connection, (c) => c === 'open' && load(), { immediate: true })
async function load() {
  try {
    files.value = await listGcodes()
    if (!file.value && files.value.length) file.value = files.value[0].path
  } catch (e: any) {
    error.value = 'Cannot list G-code files: ' + e.message
  }
}

const check = computed<Check | null>(() => {
  const c = fm.value?.check
  return c && c.file === file.value ? c : null
})

async function doCheck() {
  error.value = ''
  checking.value = true
  try {
    await run(`FM_CHECK FILENAME="${file.value.replace(/"/g, '')}"`, 'Checking')
  } catch (e: any) {
    error.value = e.message
  } finally {
    checking.value = false
  }
}

const busy = computed(() => ['printing', 'paused'].includes(printState.value))
const tolerance = computed(() => fm.value?.settings.color_tolerance ?? 60)

// Which tool prints each G-code tool: the printer's suggestion, changeable
const chosen = ref<Record<number, number>>({})
watch(
  check,
  (c) => (chosen.value = Object.fromEntries((c?.rows ?? []).map((r) => [r.tool, r.use]))),
  { immediate: true },
)
const useOf = (r: CheckRow) => chosen.value[r.tool] ?? r.use
const edited = computed(() => !!check.value?.rows.some((r) => useOf(r) !== r.use))
const mapping = computed<Record<string, number>>(() =>
  Object.fromEntries((check.value?.rows ?? []).filter((r) => useOf(r) !== r.tool).map((r) => [String(r.tool), useOf(r)])),
)
const hasMap = computed(() => Object.keys(mapping.value).length > 0)
const fits = (r: CheckRow) => slotFits(r.want, fm.value?.slots[String(useOf(r))], tolerance.value)
const allFit = computed(() => !!check.value?.rows.every(fits))
const mapLabel = computed(() => labelOf(mapping.value))

async function start(withMap: boolean | null) {
  const what = withMap === null ? '' : withMap ? ` with ${mapLabel.value}` : ' as sliced'
  if (!confirm(`Start printing ${file.value}${what}?`)) return
  error.value = ''
  try {
    await run(printCommand(file.value, withMap === null ? null : withMap ? mapping.value : {}), 'Starting print')
  } catch (e: any) {
    error.value = e.message
  }
}
function swatch(c: string) {
  const h = normColor(c)
  return { background: h ? '#' + h : 'var(--panel-2)', color: onColor(h) }
}
function slotSwatch(n: number) {
  return swatch(fm.value?.slots[String(n)]?.color ?? '')
}
function slotText(n: number) {
  const s = fm.value?.slots[String(n)]
  if (!s) return 'no tool'
  if (!s.material) return 'not set'
  return [colorName(s.color), s.material].filter(Boolean).join(' ') + (s.present === false || s.runout ? ' (empty)' : '')
}
function wantText(r: CheckRow) {
  return [colorName(r.want.color), r.want.material || '?'].filter(Boolean).join(' ')
}
</script>

<template>
  <section class="panel">
    <div class="panel-head">
      <h2>Check a file's filaments against what's loaded</h2>
    </div>
    <div class="panel-body stack">
      <p class="muted m0">
        The same check runs on its own when a print is started from Mainsail (Settings → "Check the filament before
        every print"). On a mismatch Mainsail shows a prompt instead of starting.
      </p>
      <div class="row">
        <select v-model="file" class="grow">
          <option v-for="f in files" :key="f.path" :value="f.path">{{ f.path }}</option>
        </select>
        <button @click="load">Refresh</button>
        <button class="primary" :disabled="!file || checking" @click="doCheck">Check</button>
      </div>
      <div v-if="error" class="callout err">{{ error }}</div>

      <template v-if="check">
        <div v-if="check.note" class="callout info">{{ check.note }}: nothing to compare.</div>
        <template v-else>
          <div v-if="check.ok && !edited" class="callout ok">Every tool this file uses has the right filament.</div>
          <div v-else-if="allFit && hasMap" class="callout info">
            The filaments are in other tools: printing with {{ mapLabel }} uses what's loaded.
          </div>
          <div v-else-if="allFit" class="callout ok">Every tool you picked has the right filament.</div>
          <div v-else class="callout warn">
            Some filaments aren't loaded. Drag them onto the tools you want, load the right filament, or print anyway.
          </div>

          <FilamentMapper v-model="chosen" :check="check" :disabled="busy" />
          <table class="list">
            <thead>
              <tr><th>G-code tool</th><th>File wants</th><th>Printed by</th><th>Notes</th></tr>
            </thead>
            <tbody>
              <tr v-for="r in check.rows" :key="r.tool">
                <td><b>T{{ r.tool }}</b></td>
                <td>
                  <span class="chip" :style="swatch(r.want.color)">{{ wantText(r) }}</span>
                  <span class="muted small">
                    <template v-if="r.want.color">#{{ normColor(r.want.color) }}</template>
                    {{ r.want.name }}<template v-if="r.want.nozzle"> · {{ r.want.nozzle }} mm</template
                    >
                  </span>
                </td>
                <td>
                  <span class="chip" :style="slotSwatch(useOf(r))">T{{ useOf(r) }} {{ slotText(useOf(r)) }}</span>
                </td>
                <td>
                  <template v-if="useOf(r) === r.use">
                    <span v-if="r.guess" class="warn-text">Not loaded; T{{ r.use }} is left over and prints it</span>
                    <span v-else-if="r.problems.length" class="err-text">{{ r.problems.join('; ') }}</span>
                    <span v-else-if="r.use !== r.tool" class="muted">T{{ r.tool }}: {{ r.own_problems.join('; ') }}</span>
                    <span v-else class="ok-text">OK</span>
                  </template>
                  <span v-else-if="fits(r)" class="ok-text">OK (your pick)</span>
                  <span v-else class="err-text">T{{ useOf(r) }} doesn't have this filament</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p class="muted small m0">
            Used tools from the file's {{ check.used_from === 'header' ? 'header' : check.used_from === 'usage' ? 'filament usage' : 'filament list (all)' }}.
            <template v-if="check.printer"> Slicer printer profile: {{ check.printer }}.</template>
          </p>
        </template>

        <div class="row">
          <button v-if="(check.ok && !edited) || check.note" class="primary" :disabled="busy" @click="start(null)">Start print</button>
          <template v-else>
            <button v-if="hasMap" class="primary" :disabled="busy" @click="start(true)">Print with {{ mapLabel }}</button>
            <button :disabled="busy" @click="start(false)">Print as sliced</button>
          </template>
          <span v-if="busy" class="muted">A print is running.</span>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.m0 { margin: 0; }
.small { font-size: 12px; }
.dot-sw { width: 18px; height: 18px; border-radius: 4px; border: 1px solid var(--border); flex: none; }
.nowrap { flex-wrap: nowrap; }
.chip { display: inline-block; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--border); margin-right: 6px; font-size: 12.5px; font-weight: 600; }
.warn-text { color: var(--warn); }
.err-text { color: var(--err); }
.ok-text { color: var(--ok); }
</style>
