<script setup lang="ts">
import { computed } from 'vue'
import { fm } from '../store'
import { baseFor, download, filamentPreset, presetFiles, zip } from '../lib/orca'
import { normColor, onColor } from '../lib/filament'

const rows = computed(() =>
  Object.entries(fm.value?.slots ?? {})
    .map(([n, s]) => ({ n: Number(n), s, preset: s.material ? filamentPreset(Number(n), s) : null, base: baseFor(s.material) }))
    .sort((a, b) => a.n - b.n),
)
const files = computed(() => presetFiles(fm.value?.slots ?? {}))

function all() {
  download('ToolConfig filament presets.zip', zip(files.value), 'application/zip')
}
function one(n: number) {
  const f = files.value.find((x) => x.name.startsWith(`T${n} `))
  if (f) download(f.name, f.text, 'application/json')
}
function swatch(c: string) {
  const h = normColor(c)
  return { background: h ? '#' + h : 'var(--panel-2)', color: onColor(h) }
}
</script>

<template>
  <div class="stack">
    <section class="panel">
      <div class="panel-head"><h2>Filament presets for OrcaSlicer</h2></div>
      <div class="panel-body stack">
        <p class="muted m0">
          One preset per loaded tool, named after the tool, with its type, colour and temperature. Each one builds on
          Orca's matching "Generic" preset. In Orca: <b>File → Import → Import Configs…</b> and pick the .json files
          (or the .zip). Then choose <i>T0 …</i>, <i>T1 …</i> in the plate's filament list, in tool order.
        </p>
        <table class="list">
          <thead><tr><th>Tool</th><th>Preset</th><th>Based on</th><th></th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.n">
              <td><span class="chip" :style="swatch(r.s.color)">T{{ r.n }}</span></td>
              <td>
                <template v-if="r.preset">{{ r.preset.name }}</template>
                <span v-else class="muted">no material set: skipped</span>
              </td>
              <td>
                <template v-if="r.preset">
                  {{ r.base.inherits }}
                  <span v-if="!r.base.exact" class="warn-text" title="Orca has no Generic preset for this type">(closest)</span>
                </template>
              </td>
              <td><button v-if="r.preset" class="small" @click="one(r.n)">.json</button></td>
            </tr>
          </tbody>
        </table>
        <div class="row">
          <button class="primary" :disabled="!files.length" @click="all">Download all (.zip)</button>
          <span class="muted">{{ files.length }} preset{{ files.length === 1 ? '' : 's' }}</span>
        </div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head"><h2>Printer profile: one extruder per tool</h2></div>
      <div class="panel-body stack">
        <p class="muted m0">
          Orca keeps the nozzle size in the printer profile (Printer settings → Extruder 1, 2, …). It can't
          read them from Klipper, so set it to match. The profile must be a multi-extruder one, not "single extruder
          multi material".
        </p>
        <table class="list">
          <thead><tr><th>Orca extruder</th><th>Tool</th><th>Nozzle diameter</th><th>Extruder colour</th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.n">
              <td>Extruder {{ r.n + 1 }}</td>
              <td>T{{ r.n }}</td>
              <td>{{ r.s.nozzle ?? '?' }} mm</td>
              <td><span v-if="normColor(r.s.color)" class="mono">#{{ normColor(r.s.color) }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.m0 { margin: 0; }
.chip { display: inline-block; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--border); font-weight: 600; }
.warn-text { color: var(--warn); font-size: 12px; }
</style>
