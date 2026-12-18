<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'

const props = defineProps<{
  open: boolean
  jobId: string
  originalUrl: string
  cutoutUrl: string
  busy?: boolean
}>()
const emit = defineEmits<{
  close: []
  apply: [payload: { keepMask: Blob; eraseMask: Blob }]
}>()

type BrushMode = 'keep' | 'erase'
type ViewMode = 'original' | 'cutout'

const canvasRef = ref<HTMLCanvasElement | null>(null)
const originalImage = ref<HTMLImageElement | null>(null)
const cutoutImage = ref<HTMLImageElement | null>(null)
const brushMode = ref<BrushMode>('keep')
const viewMode = ref<ViewMode>('cutout')
const brushSize = ref(36)
const loading = ref(false)
const loadError = ref('')
const canUndo = ref(false)

let keepCanvas: HTMLCanvasElement | null = null
let eraseCanvas: HTMLCanvasElement | null = null
let resultCanvas: HTMLCanvasElement | null = null
let restoredCanvas: HTMLCanvasElement | null = null
let lastPoint: { x: number; y: number } | null = null
let painting = false
let previewFrame: number | null = null
let lastSnapshot: { keep: ImageData; erase: ImageData } | null = null

const brushLabel = computed(() => brushMode.value === 'keep' ? '补回' : '擦除')

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.decoding = 'async'
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('图片加载失败'))
    image.src = url
  })
}

function maskContext(canvas: HTMLCanvasElement | null) {
  return canvas?.getContext('2d', { willReadFrequently: true }) ?? null
}

function captureMasks() {
  const keepContext = maskContext(keepCanvas)
  const eraseContext = maskContext(eraseCanvas)
  if (!keepCanvas || !eraseCanvas || !keepContext || !eraseContext) return null
  return {
    keep: keepContext.getImageData(0, 0, keepCanvas.width, keepCanvas.height),
    erase: eraseContext.getImageData(0, 0, eraseCanvas.width, eraseCanvas.height),
  }
}

function restoreMasks(snapshot: { keep: ImageData; erase: ImageData }) {
  const keepContext = maskContext(keepCanvas)
  const eraseContext = maskContext(eraseCanvas)
  if (!keepCanvas || !eraseCanvas || !keepContext || !eraseContext) return
  keepContext.putImageData(snapshot.keep, 0, 0)
  eraseContext.putImageData(snapshot.erase, 0, 0)
}

function clearMask(canvas: HTMLCanvasElement | null) {
  const context = maskContext(canvas)
  if (!canvas || !context) return
  context.clearRect(0, 0, canvas.width, canvas.height)
}

function drawCheckerboard(context: CanvasRenderingContext2D, width: number, height: number) {
  const size = Math.max(12, Math.round(Math.min(width, height) / 36))
  for (let y = 0; y < height; y += size) {
    for (let x = 0; x < width; x += size) {
      context.fillStyle = ((x / size + y / size) % 2 === 0) ? '#eeeae2' : '#d8d2c7'
      context.fillRect(x, y, size, size)
    }
  }
}

function drawMaskOverlay(
  context: CanvasRenderingContext2D,
  mask: HTMLCanvasElement | null,
  color: string,
) {
  if (!mask) return
  const tint = document.createElement('canvas')
  tint.width = mask.width
  tint.height = mask.height
  const tintContext = tint.getContext('2d')
  if (!tintContext) return
  tintContext.fillStyle = color
  tintContext.fillRect(0, 0, tint.width, tint.height)
  tintContext.globalCompositeOperation = 'destination-in'
  tintContext.drawImage(mask, 0, 0)
  context.save()
  context.globalAlpha = 0.34
  context.drawImage(tint, 0, 0)
  context.restore()
}

function offscreenCanvas(
  canvas: HTMLCanvasElement | null,
  width: number,
  height: number,
) {
  const target = canvas ?? document.createElement('canvas')
  target.width = width
  target.height = height
  return target
}

function redraw() {
  const canvas = canvasRef.value
  const original = originalImage.value
  const cutout = cutoutImage.value
  const context = canvas?.getContext('2d')
  if (!canvas || !context || !original || !cutout) return
  context.clearRect(0, 0, canvas.width, canvas.height)
  if (viewMode.value === 'original') {
    context.drawImage(original, 0, 0)
  } else {
    resultCanvas = offscreenCanvas(resultCanvas, canvas.width, canvas.height)
    const resultContext = resultCanvas.getContext('2d')
    if (!resultContext) return
    resultContext.drawImage(cutout, 0, 0)
    if (keepCanvas) {
      restoredCanvas = offscreenCanvas(restoredCanvas, canvas.width, canvas.height)
      const restoredContext = restoredCanvas.getContext('2d')
      if (restoredContext) {
        restoredContext.drawImage(original, 0, 0)
        restoredContext.globalCompositeOperation = 'destination-in'
        restoredContext.drawImage(keepCanvas, 0, 0)
        resultContext.drawImage(restoredCanvas, 0, 0)
      }
    }
    if (eraseCanvas) {
      resultContext.save()
      resultContext.globalCompositeOperation = 'destination-out'
      resultContext.drawImage(eraseCanvas, 0, 0)
      resultContext.restore()
    }
    drawCheckerboard(context, canvas.width, canvas.height)
    context.drawImage(resultCanvas, 0, 0)
  }
  drawMaskOverlay(context, eraseCanvas, '#d64c3f')
  drawMaskOverlay(context, keepCanvas, '#26a269')
}

async function prepare() {
  if (!props.open || !props.originalUrl || !props.cutoutUrl) return
  loading.value = true
  loadError.value = ''
  try {
    const [original, cutout] = await Promise.all([
      loadImage(props.originalUrl),
      loadImage(props.cutoutUrl),
    ])
    originalImage.value = original
    cutoutImage.value = cutout
    keepCanvas = document.createElement('canvas')
    eraseCanvas = document.createElement('canvas')
    lastSnapshot = null
    canUndo.value = false
    for (const mask of [keepCanvas, eraseCanvas]) {
      mask.width = original.naturalWidth
      mask.height = original.naturalHeight
      clearMask(mask)
    }
    await nextTick()
    const canvas = canvasRef.value
    if (canvas) {
      canvas.width = original.naturalWidth
      canvas.height = original.naturalHeight
      redraw()
    }
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '修整图片加载失败'
  } finally {
    loading.value = false
  }
}

function canvasPoint(event: PointerEvent) {
  const canvas = canvasRef.value
  if (!canvas) return null
  const bounds = canvas.getBoundingClientRect()
  return {
    x: (event.clientX - bounds.left) * canvas.width / Math.max(1, bounds.width),
    y: (event.clientY - bounds.top) * canvas.height / Math.max(1, bounds.height),
  }
}

function paintSegment(from: { x: number; y: number } | null, to: { x: number; y: number }) {
  const active = brushMode.value === 'keep' ? keepCanvas : eraseCanvas
  const inactive = brushMode.value === 'keep' ? eraseCanvas : keepCanvas
  const activeContext = maskContext(active)
  const inactiveContext = maskContext(inactive)
  if (!activeContext || !inactiveContext) return

  for (const [context, operation] of [
    [activeContext, 'source-over'],
    [inactiveContext, 'destination-out'],
  ] as const) {
    context.save()
    context.globalCompositeOperation = operation
    context.strokeStyle = '#fff'
    context.fillStyle = '#fff'
    context.lineCap = 'round'
    context.lineJoin = 'round'
    context.lineWidth = brushSize.value
    context.beginPath()
    if (from) context.moveTo(from.x, from.y)
    else context.moveTo(to.x, to.y)
    context.lineTo(to.x, to.y)
    context.stroke()
    if (!from) {
      context.beginPath()
      context.arc(to.x, to.y, brushSize.value / 2, 0, Math.PI * 2)
      context.fill()
    }
    context.restore()
  }
  schedulePreview()
}

function schedulePreview() {
  if (previewFrame !== null) return
  previewFrame = window.requestAnimationFrame(() => {
    previewFrame = null
    redraw()
  })
}

function pointerDown(event: PointerEvent) {
  if (loading.value || props.busy) return
  const point = canvasPoint(event)
  if (!point) return
  lastSnapshot = captureMasks()
  canUndo.value = Boolean(lastSnapshot)
  painting = true
  lastPoint = point
  canvasRef.value?.setPointerCapture(event.pointerId)
  paintSegment(null, point)
}

function pointerMove(event: PointerEvent) {
  if (!painting) return
  const point = canvasPoint(event)
  if (!point) return
  paintSegment(lastPoint, point)
  lastPoint = point
}

function pointerUp() {
  if (!painting) return
  painting = false
  lastPoint = null
  redraw()
}

function clearMasks() {
  lastSnapshot = captureMasks()
  canUndo.value = Boolean(lastSnapshot)
  clearMask(keepCanvas)
  clearMask(eraseCanvas)
  redraw()
}

function undoLastStep() {
  if (!lastSnapshot) return
  restoreMasks(lastSnapshot)
  lastSnapshot = null
  canUndo.value = false
  redraw()
}

function maskBlob(canvas: HTMLCanvasElement | null): Promise<Blob> {
  return new Promise((resolve, reject) => {
    if (!canvas) {
      reject(new Error('笔刷蒙版尚未初始化'))
      return
    }
    // The preview uses brush opacity. The API expects a black-and-white mask.
    const flattened = document.createElement('canvas')
    flattened.width = canvas.width
    flattened.height = canvas.height
    const context = flattened.getContext('2d')
    if (!context) {
      reject(new Error('无法生成笔刷蒙版'))
      return
    }
    context.fillStyle = '#000'
    context.fillRect(0, 0, flattened.width, flattened.height)
    context.drawImage(canvas, 0, 0)
    flattened.toBlob((blob) => {
      if (blob) resolve(blob)
      else reject(new Error('无法生成笔刷蒙版'))
    }, 'image/png')
  })
}

async function apply() {
  if (props.busy) return
  try {
    const [keepMask, eraseMask] = await Promise.all([
      maskBlob(keepCanvas),
      maskBlob(eraseCanvas),
    ])
    emit('apply', { keepMask, eraseMask })
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '无法提交笔刷'
  }
}

watch(() => [props.open, props.originalUrl, props.cutoutUrl], () => {
  if (props.open) void prepare()
})
watch([brushMode, viewMode], redraw)
</script>

<template>
  <Teleport to="body">
    <Transition name="painter">
      <div
        v-if="open"
        class="fixed inset-0 z-[70] flex items-center justify-center bg-ink/70 p-4 backdrop-blur-sm"
        @click.self="emit('close')"
      >
        <section class="flex max-h-[94vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl bg-paper shadow-2xl">
          <header class="flex items-start justify-between gap-4 border-b border-warm-300 px-5 py-4">
            <div>
              <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">MANUAL CUTOUT</p>
              <h2 class="font-display text-2xl">手动修整抠图范围</h2>
              <p class="mt-1 text-xs text-ink-soft">
                绿色表示从原图补回该区域，红色表示从当前抠图结果中擦除。
                应用后直接更新当前透明图，不会重新识别整件商品。
              </p>
            </div>
            <button class="text-sm text-ink-faint hover:text-ink" @click="emit('close')">关闭</button>
          </header>

          <div class="flex flex-wrap items-center gap-3 border-b border-warm-300 px-5 py-3 text-xs">
            <div class="flex border border-warm-300">
              <button
                class="px-3 py-1.5"
                :class="brushMode === 'keep' ? 'bg-sage text-paper' : ''"
                @click="brushMode = 'keep'"
              >补回</button>
              <button
                class="px-3 py-1.5"
                :class="brushMode === 'erase' ? 'bg-red-700 text-paper' : ''"
                @click="brushMode = 'erase'"
              >擦除</button>
            </div>
            <label class="flex items-center gap-2 text-ink-soft">
              笔刷 {{ brushSize }}px
              <input v-model.number="brushSize" type="range" min="6" max="180" step="2" />
            </label>
            <div class="ml-auto flex gap-2">
              <button
                class="btn-rect px-3 py-1 text-[10px]"
                :class="viewMode === 'original' ? 'bg-warm-100' : ''"
                @click="viewMode = viewMode === 'original' ? 'cutout' : 'original'"
              >{{ viewMode === 'original' ? '查看抠图结果' : '查看原图' }}</button>
              <button
                class="btn-rect px-3 py-1 text-[10px] disabled:cursor-not-allowed disabled:opacity-35"
                :disabled="!canUndo"
                title="撤销最近一次涂抹或清空操作"
                @click="undoLastStep"
              >撤销上一步</button>
              <button class="btn-rect px-3 py-1 text-[10px]" @click="clearMasks">清空涂抹</button>
            </div>
          </div>

          <div class="min-h-0 flex-1 overflow-auto bg-warm-100 p-4">
            <div v-if="loading" class="flex min-h-80 items-center justify-center text-sm text-ink-faint">
              正在准备笔刷画布…
            </div>
            <p v-else-if="loadError" class="py-10 text-center text-sm text-red-700">{{ loadError }}</p>
            <canvas
              v-show="!loading && !loadError"
              ref="canvasRef"
              class="mx-auto block max-h-[64vh] max-w-full cursor-crosshair touch-none border border-warm-300 bg-white shadow-sm"
              @pointerdown.prevent="pointerDown"
              @pointermove.prevent="pointerMove"
              @pointerup.prevent="pointerUp"
              @pointercancel="pointerUp"
            ></canvas>
          </div>

          <footer class="flex items-center justify-between gap-3 border-t border-warm-300 px-5 py-4">
            <p class="text-xs text-ink-faint">
              当前工具：{{ brushLabel }}。棋盘格表示当前透明区域，可多次涂改，提交前不会覆盖当前抠图。
            </p>
            <div class="flex gap-2">
              <button class="btn-rect px-4 py-2 text-xs" :disabled="busy" @click="emit('close')">取消</button>
              <button
                class="btn-cta px-5 py-2 text-sm"
                :disabled="busy || loading || !!loadError"
                @click="apply"
              >{{ busy ? '正在应用…' : '应用修整' }}</button>
            </div>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.painter-enter-active,
.painter-leave-active {
  transition: opacity 0.18s ease;
}
.painter-enter-from,
.painter-leave-to {
  opacity: 0;
}
</style>
