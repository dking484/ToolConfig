<script setup lang="ts">
// Pops up when a print was stopped by the check (Mainsail shows its prompt
// at the same time): map the filaments here and start the print.
import { computed, ref, watch } from 'vue'
import { filamentOn, fm, run } from '../store'
import { mapLabel, printCommand, slotFits } from '../lib/filament'
import FilamentMapper from './FilamentMapper.vue'

const dismissed = ref<number | null>(null)
const check = computed(() => {
  const c = fm.value?.check
  return filamentOn.value && c?.pending && c.time !== dismissed.value ? c : null
})
const chosen = ref<Record<number, number>>({})
watch(
  () => check.value?.time,
  () => (chosen.value = Object.fromEntries((check.value?.rows ?? []).map((r) => [r.tool, r.use]))),
  { immediate: true },
)
const mapping = computed<Record<string, number>>(() =>
  Object.fromEntries(
    (check.value?.rows ?? []).filter((r) => (chosen.value[r.tool] ?? r.use) !== r.tool).map((r) => [String(r.tool), chosen.value[r.tool] ?? r.use]),
  ),
)
const allFit = computed(() =>
  (check.value?.rows ?? []).every((r) =>
    slotFits(r.want, fm.value?.slots[String(chosen.value[r.tool] ?? r.use)], fm.value?.settings.color_tolerance ?? 60),
  ),
)
const error = ref('')

async function print(withMap: boolean) {
  if (!check.value) return
  error.value = ''
  try {
    await run(printCommand(check.value.file, withMap ? mapping.value : {}), 'Starting print')
  } catch (e: any) {
    error.value = e.message
  }
}
async function cancel() {
  if (check.value) dismissed.value = check.value.time ?? null
  try {
    await run('FM_CLOSE_PROMPT', 'Cancelling')
  } catch {
    /* the dialog is closed anyway */
  }
}
</script>

<template>
  <div v-if="check" class="modal-back">
    <section class="modal panel">
      <div class="panel-head">
        <h2 class="grow">Which tool prints each filament?</h2>
        <button class="ghost small" title="Close (the print stays stopped)" @click="dismissed = check.time ?? null">✕</button>
      </div>
      <div class="panel-body stack">
        <p class="muted m0">
          <b>{{ check.file }}</b> wasn't started:
          <template v-if="(check.unmatched ?? 0) > 1">{{ check.unmatched }} of its colours aren't loaded.</template>
          <template v-else>its filaments don't match what's loaded.</template>
          The tools below are the closest guess. Move any filament to the tool you want, then print.
        </p>
        <FilamentMapper v-model="chosen" :check="check" />
        <div v-if="error" class="callout err">{{ error }}</div>
        <div class="row">
          <button class="primary" @click="print(true)">
            {{ Object.keys(mapping).length ? 'Print with ' + mapLabel(mapping) : 'Print' }}
          </button>
          <button @click="print(false)">Print as sliced</button>
          <span class="grow" />
          <span v-if="!allFit" class="warn-text small">Some filaments will print in another colour.</span>
          <button class="ghost" @click="cancel">Cancel</button>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.m0 { margin: 0; }
.small { font-size: 12.5px; }
.warn-text { color: var(--warn); }
</style>
