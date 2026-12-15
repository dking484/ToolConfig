<script setup lang="ts">
import { computed } from 'vue'
import { fm, tc } from '../store'
import FilamentCard from './FilamentCard.vue'

defineEmits<{ go: [tab: 'tools'] }>()

const tools = computed(() =>
  Object.keys(fm.value?.slots ?? {})
    .map(Number)
    .sort((a, b) => a - b),
)
// physical tool -> G-code tools it prints during this print
const printsFor = computed(() => {
  const out: Record<number, number[]> = {}
  for (const [l, p] of Object.entries(fm.value?.map ?? {})) (out[p] ??= []).push(Number(l))
  return out
})
const out = computed(() =>
  tools.value
    .filter((n) => fm.value!.slots[n].runout)
    .map((n) => {
      const s = fm.value!.slots[n]
      const left = s.remaining === null ? '' : s.remaining > 0 ? ` ${s.remaining} mm left.` : ' Its tube is used up.'
      const next = s.backup_tool === null ? 'No backup tool: the print pauses.' : `T${s.backup_tool} takes over.`
      return { n, text: `T${n} ran out of filament.${left} ${fm.value!.print_active ? next : ''}` }
    }),
)
const jammed = computed(() => tools.value.filter((n) => fm.value!.slots[n].jam))
const events = computed(() => [...(fm.value?.events ?? [])].reverse())
</script>

<template>
  <div v-if="fm" class="stack">
    <div v-for="o in out" :key="o.n" class="callout warn">{{ o.text }}</div>
    <div v-for="n in jammed" :key="'j' + n" class="callout err">
      T{{ n }}'s filament stopped moving while its runout sensor still sees filament: it looks stuck. Clear it, then resume.
    </div>
    <p class="muted intro">
      Set what's loaded in each tool. When a tool runs out it uses up the filament still in its tube, then a tool with
      the same material, colour and nozzle size takes over. Each tool's sensors and tube length are on its card on
      the <a href="#tools" @click="$emit('go', 'tools')">Tools</a> tab.
    </p>
    <div class="cards">
      <FilamentCard
        v-for="n in tools"
        :key="n"
        :tool="n"
        :slot-data="fm.slots[String(n)]"
        :active="tc.tool_number === n"
        :prints-for="printsFor[n] ?? []"
        :remapped-to="fm.map[String(n)]"
      />
    </div>
    <section class="panel">
      <div class="panel-head"><h2>Recent events</h2></div>
      <div class="panel-body">
        <p v-if="!events.length" class="muted m0">Nothing yet.</p>
        <ul v-else class="events">
          <li v-for="(e, i) in events" :key="i">{{ e.text }}</li>
        </ul>
      </div>
    </section>
  </div>
  <div v-else class="callout info">Waiting for Klipper.</div>
</template>

<style scoped>
.cards { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); align-items: start; }
.intro { margin: 0; max-width: 900px; }
.m0 { margin: 0; }
.events { margin: 0; padding-left: 18px; }
.events li { padding: 2px 0; }
</style>
