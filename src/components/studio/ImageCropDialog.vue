<script setup lang="ts">
import { computed, ref, watch } from 'vue'

type CropRect = { x: number; y: number; width: number; height: number }
type Direction = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'

const props = defineProps<{
  open: boolean
  src: string
  crop?: CropRect
}>()
const emit = defineEmits<{
  close: []
  apply: [crop: CropRect]
}>()

const imageRef = ref<HTMLImageElement | null>(null)
const crop = ref<CropRect>({ x: 0, y: 0, width: 1, height: 1 })
const loadError = ref('')

const handles: Array<{ direction: Direction; className: string }> = [
  { direction: 'nw', className: '-left-1.5 -top-1.5 cursor-nwse-resize' },
  { direction: 'n', className: 'left-1/2 -top-1.5 -translate-x-1/2 cursor-ns-resize' },
  { direction: 'ne', className: '-right-1.5 -top-1.5 cursor-nesw-resize' },
  { direction: 'e', className: '-right-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize' },
  { direction: 'se', className: '-right-1.5 -bottom-1.5 cursor-nwse-resize' },
  { direction: 's', className: 'left-1/2 -bottom-1.5 -translate-x-1/2 cursor-ns-resize' },
  { direction: 'sw', className: '-left-1.5 -bottom-1.5 cursor-nesw-resize' },
  { direction: 'w', className: '-left-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize' },
]

const cropStyle = computed(() => ({
  left: `${crop.value.x * 100}%`,
  top: `${crop.value.y * 100}%`,
  width: `${crop.value.width * 100}%`,
  height: `${crop.value.height * 100}%`,
}))

function normalize(value: CropRect): CropRect {
  const width = Math.max(0.02, Math.min(1, value.width))
  const height = Math.max(0.02, Math.min(1, value.height))
  return {
    x: Math.max(0, Math.min(1 - width, value.x)),
    y: Math.max(0, Math.min(1 - height, value.y)),
    width,
    height,
  }
}

function bounds() {
  return imageRef.value?.getBoundingClientRect() ?? null
}

function startMove(event: PointerEvent) {
  const area = bounds()
  if (!area) return
  event.preventDefault()
  event.stopPropagation()
  const startX = event.clientX
  const startY = event.clientY
  const origin = { ...crop.value }
  const move = (next: PointerEvent) => {
    crop.value = normalize({
      ...origin,
      x: origin.x + (next.clientX - startX) / area.width,
      y: origin.y + (next.clientY - startY) / area.height,
    })
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    window.removeEventListener('pointercancel', end)
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', end)
}

function startResize(event: PointerEvent, direction: Direction) {
  const area = bounds()
  if (!area) return
  event.preventDefault()
  event.stopPropagation()
  const startX = event.clientX
  const startY = event.clientY
  const origin = { ...crop.value }
  const move = (next: PointerEvent) => {
    const dx = (next.clientX - startX) / area.width
    const dy = (next.clientY - startY) / area.height
    let left = origin.x
    let top = origin.y
    let right = origin.x + origin.width
    let bottom = origin.y + origin.height
    if (direction.includes('w')) left = Math.max(0, Math.min(right - 0.02, left + dx))
    if (direction.includes('e')) right = Math.min(1, Math.max(left + 0.02, right + dx))
    if (direction.includes('n')) top = Math.max(0, Math.min(bottom - 0.02, top + dy))
    if (direction.includes('s')) bottom = Math.min(1, Math.max(top + 0.02, bottom + dy))
    crop.value = {
      x: left,
      y: top,
      width: right - left,
      height: bottom - top,
    }
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    window.removeEventListener('pointercancel', end)
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', end)
}

function apply() {
  emit('apply', normalize(crop.value))
}

watch(() => [props.open, props.src, props.crop], () => {
  if (!props.open) return
  loadError.value = ''
  crop.value = normalize(props.crop ?? { x: 0, y: 0, width: 1, height: 1 })
})
</script>

<template>
  <Teleport to="body">
    <Transition name="crop-dialog">
      <div
        v-if="open"
        class="fixed inset-0 z-[70] flex items-center justify-center bg-ink/70 p-4 backdrop-blur-sm"
        @click.self="emit('close')"
      >
        <section class="flex max-h-[94vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl bg-paper shadow-2xl">
          <header class="flex items-start justify-between border-b border-warm-300 px-5 py-4">
            <div>
              <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">IMAGE CROP</p>
              <h2 class="font-display text-2xl">剪裁图片</h2>
              <p class="mt-1 text-xs text-ink-soft">拖动画框选择保留区域，八个控制点可调整边界。</p>
            </div>
            <button class="text-sm text-ink-faint hover:text-ink" @click="emit('close')">关闭</button>
          </header>

          <div class="min-h-0 flex-1 overflow-auto bg-warm-100 p-5">
            <div class="relative mx-auto w-fit max-w-full">
              <img
                ref="imageRef"
                :src="src"
                alt="待剪裁图片"
                draggable="false"
                class="block max-h-[64vh] max-w-full select-none"
                @load="loadError = ''"
                @error="loadError = '图片加载失败'"
              />
              <div
                class="absolute cursor-move border-2 border-white shadow-[0_0_0_9999px_rgba(20,18,16,0.55)]"
                :style="cropStyle"
                @pointerdown="startMove"
              >
                <button
                  v-for="handle in handles"
                  :key="handle.direction"
                  type="button"
                  class="absolute h-4 w-4 rounded-full border-2 border-white bg-sage shadow"
                  :class="handle.className"
                  @pointerdown="startResize($event, handle.direction)"
                ></button>
              </div>
              <p v-if="loadError" class="absolute inset-0 flex items-center justify-center text-sm text-red-700">
                {{ loadError }}
              </p>
            </div>
          </div>

          <footer class="flex items-center justify-between border-t border-warm-300 px-5 py-4">
            <button
              class="btn-rect px-3 py-1.5 text-xs"
              @click="crop = { x: 0, y: 0, width: 1, height: 1 }"
            >恢复完整图片</button>
            <div class="flex gap-2">
              <button class="btn-rect px-4 py-2 text-xs" @click="emit('close')">取消</button>
              <button class="btn-cta px-5 py-2 text-sm" :disabled="!!loadError" @click="apply">应用剪裁</button>
            </div>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.crop-dialog-enter-active,
.crop-dialog-leave-active {
  transition: opacity 0.18s ease;
}
.crop-dialog-enter-from,
.crop-dialog-leave-to {
  opacity: 0;
}
</style>
