<script setup lang="ts">
// A tool's filament sensors, shown on its card on the Tools tab (edited in
// the tool's Edit page)
import { computed } from 'vue'
import { fm } from '../store'

const props = defineProps<{ tool: number }>()
const slot = computed(() => fm.value?.slots[String(props.tool)])

const short = (full: string) => full.split(' ').slice(1).join(' ')
const runoutText = computed(() => {
  const s = slot.value!
  if (s.sensor_choice === 'none') return 'none (fed directly)'
  const name = s.sensor || s.sensor_found
  if (!name) return 'none found'
  if (s.bypass) return `${short(name)}, bypassed`
  return `${short(name)}, ${s.present === false ? 'empty' : 'loaded'}`
})
const motionText = computed(() => {
  const s = slot.value!
  const name = s.motion || s.motion_found
  if (!name) return 'none'
  return s.jam ? `${short(name)}, stuck` : short(name)
})
</script>

<template>
  <div v-if="slot" class="sensors">
    <b>Filament sensors</b>
    <table class="kv">
      <tbody>
        <tr><td>Runout</td><td :class="{ 'warn-text': slot.bypass }">{{ runoutText }}</td></tr>
        <tr><td>Motion</td><td :class="{ 'err-text': slot.jam }">{{ motionText }}</td></tr>
        <tr v-if="slot.sensor_choice !== 'none'">
          <td>Tube</td>
          <td>
            <template v-if="slot.tube_length">{{ slot.tube_length }} mm</template>
            <span v-else class="warn-text">length not set</span>
            · margin {{ slot.margin_mm }} mm<span v-if="slot.margin === null" class="muted"> (all tools)</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.sensors { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border); font-size: 13px; }
.warn-text { color: var(--warn); }
.err-text { color: var(--err); }
</style>
