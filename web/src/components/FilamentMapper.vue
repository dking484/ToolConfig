<script setup lang="ts">
// Drag each filament the slicer wants (top) onto the tool that should print
// it (bottom). On touch screens: tap a filament, then tap a tool.
import { computed, ref } from 'vue'
import { fm } from '../store'
import { colorName, normColor, onColor, slotFits, type Check, type CheckRow } from '../lib/filament'

const props = defineProps<{ check: Check; modelValue: Record<number, number>; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [Record<number, number>] }>()

const selected = ref<number | null>(null)
const over = ref<number | null>(null)
const tools = computed(() => Object.keys(fm.value?.slots ?? {}).map(Number))
const tolerance = computed(() => fm.value?.settings.color_tolerance ?? 60)

const useOf = (r: CheckRow) => props.modelValue[r.tool] ?? r.use
const slot = (n: number) => fm.value?.slots[String(n)]
const fits = (r: CheckRow) => slotFits(r.want, slot(useOf(r)), tolerance.value)
const rowsOn = (n: number) => props.check.rows.filter((r) => useOf(r) === n)

function assign(logical: number, tool: number) {
  if (props.disabled) return
  emit('update:modelValue', { ...props.modelValue, [logical]: tool })
  selected.value = null
}
function onDrop(e: DragEvent, tool: number) {
  over.value = null
  const l = Number(e.dataTransfer?.getData('text/plain'))
  if (!Number.isNaN(l)) assign(l, tool)
}
function onDragStart(e: DragEvent, logical: number) {
  e.dataTransfer?.setData('text/plain', String(logical))
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
  selected.value = logical
}
function tapFilament(logical: number) {
  selected.value = selected.value === logical ? null : logical
}
function tapTool(tool: number) {
  if (selected.value !== null) assign(selected.value, tool)
}
function reset() {
  emit('update:modelValue', Object.fromEntries(props.check.rows.map((r) => [r.tool, r.use])))
}

function sw(c: string) {
  const h = normColor(c)
  return { background: h ? '#' + h : 'var(--panel-2)', color: onColor(h) }
}
function wantText(r: CheckRow) {
  return [colorName(r.want.color), r.want.material || '?'].filter(Boolean).join(' ')
}
function toolText(n: number) {
  const s = slot(n)
  if (!s?.material) return 'not set'
  return [colorName(s.color), s.material].filter(Boolean).join(' ')
}
function toolEmpty(n: number) {
  const s = slot(n)
  return s?.present === false || !!s?.runout
}
const edited = computed(() => props.check.rows.some((r) => useOf(r) !== r.use))
</script>

<template>
  <div class="mapper stack">
    <div>
      <div class="label row">
        <span class="grow">The slicer wants</span>
        <span class="muted hint">Drag each one onto the tool that should print it, or tap it, then tap a tool.</span>
      </div>
      <div class="wants">
        <div
          v-for="r in check.rows"
          :key="r.tool"
          class="want"
          :class="{ sel: selected === r.tool, bad: !fits(r) }"
          :draggable="!disabled"
          @dragstart="onDragStart($event, r.tool)"
          @dragend="selected = null"
          @click="tapFilament(r.tool)"
        >
          <span class="sw" :style="sw(r.want.color)">T{{ r.tool }}</span>
          <span class="txt">
            <b>{{ wantText(r) }}</b>
            <span class="muted small">
              <template v-if="r.want.color">#{{ normColor(r.want.color) }}</template>
              → T{{ useOf(r) }}<template v-if="!fits(r)"> (doesn't match)</template>
            </span>
          </span>
        </div>
      </div>
    </div>

    <div>
      <div class="label row">
        <span class="grow">Tools on the printer</span>
        <button v-if="edited" class="small ghost" :disabled="disabled" @click="reset">Back to the suggestion</button>
      </div>
      <div class="tools">
        <div
          v-for="n in tools"
          :key="n"
          class="tool panel"
          :class="{ over: over === n, target: selected !== null }"
          @dragover.prevent="over = n"
          @dragleave="over = over === n ? null : over"
          @drop.prevent="onDrop($event, n)"
          @click="tapTool(n)"
        >
          <div class="head" :style="sw(slot(n)?.color ?? '')">
            <b>T{{ n }}</b>
            <span>{{ toolText(n) }}</span>
          </div>
          <div class="body">
            <div class="muted small">
              <template v-if="slot(n)?.color">#{{ slot(n)?.color }}</template>
              <span v-if="toolEmpty(n)" class="err-text"> · empty</span>
            </div>
            <div v-if="!rowsOn(n).length" class="muted small drop">Drop a filament here</div>
            <div
              v-for="r in rowsOn(n)"
              :key="r.tool"
              class="placed"
              :class="{ bad: !fits(r) }"
              :draggable="!disabled"
              @dragstart.stop="onDragStart($event, r.tool)"
              @click.stop="tapFilament(r.tool)"
            >
              <span class="dot-sw" :style="sw(r.want.color)" />
              G-code T{{ r.tool }} · {{ wantText(r) }}
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.label { font-weight: 600; margin-bottom: 6px; }
.hint { font-weight: 400; font-size: 12px; }
.small { font-size: 12px; }
.wants { display: flex; flex-wrap: wrap; gap: 8px; }
.want {
  display: flex; align-items: center; gap: 8px; padding: 6px 10px 6px 6px; border: 1px solid var(--border);
  border-radius: 8px; background: var(--panel-2); cursor: grab; user-select: none; touch-action: manipulation;
}
.want.sel { outline: 2px solid var(--accent); }
.want.bad { border-color: var(--warn); }
.sw { width: 34px; height: 34px; border-radius: 6px; display: grid; place-items: center; font-weight: 700; font-size: 12px; border: 1px solid var(--border); flex: none; }
.txt { display: flex; flex-direction: column; line-height: 1.25; }
.tools { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.tool { overflow: hidden; cursor: default; }
.tool.target { cursor: pointer; border-style: dashed; }
.tool.over { border-color: var(--accent); border-style: solid; }
.head { display: flex; gap: 8px; align-items: baseline; padding: 8px 10px; border-bottom: 1px solid var(--border); }
.body { padding: 8px 10px; display: flex; flex-direction: column; gap: 6px; min-height: 64px; }
.drop { border: 1px dashed var(--border); border-radius: 6px; padding: 6px; text-align: center; }
.placed { display: flex; align-items: center; gap: 6px; font-size: 12.5px; padding: 3px 6px; border-radius: 6px; background: var(--panel-2); cursor: grab; }
.placed.bad { color: var(--warn); }
.dot-sw { width: 14px; height: 14px; border-radius: 3px; border: 1px solid var(--border); flex: none; }
.err-text { color: var(--err); }
</style>
