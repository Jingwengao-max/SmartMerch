<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { replaceAssetUrls } from '@/services/worksApi'
import { assetUrl, renderPoster, type PosterDocument, type PosterElement } from '@/services/posterApi'
import { FONT_GROUPS, fontStack, resolveFontId } from '@/data/fonts'
import { useWorks } from '@/composables/useWorks'
import { fitTextElementToBox, normalizeTextElements } from '@/utils/textBox'
import ImageCropDialog from './ImageCropDialog.vue'

const props = defineProps<{ document: PosterDocument }>()
const emit = defineEmits<{ 'update:document': [value: PosterDocument] }>()
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const { state: worksState, isDirty, requestSave } = useWorks()

type Guide = { axis: 'x' | 'y'; position: number }
type GeometryField = { key: 'x' | 'y' | 'width' | 'height'; label: string }
type ResizeDirection = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'

const SNAP_THRESHOLD = 8
const MIN_ELEMENT_SIZE = 30
const RESIZE_HANDLES: Array<{ direction: ResizeDirection; className: string }> = [
  { direction: 'nw', className: '-left-1.5 -top-1.5 cursor-nwse-resize' },
  { direction: 'n', className: 'left-1/2 -top-1.5 -translate-x-1/2 cursor-ns-resize' },
  { direction: 'ne', className: '-right-1.5 -top-1.5 cursor-nesw-resize' },
  { direction: 'e', className: '-right-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize' },
  { direction: 'se', className: '-right-1.5 -bottom-1.5 cursor-nwse-resize' },
  { direction: 's', className: 'left-1/2 -bottom-1.5 -translate-x-1/2 cursor-ns-resize' },
  { direction: 'sw', className: '-left-1.5 -bottom-1.5 cursor-nesw-resize' },
  { direction: 'w', className: '-left-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize' },
]
const TITLE_ROLES = new Set(['title', 'heroTitle', 'name'])
const ROLE_LABELS: Record<string, string> = {
  product: '商品主体',
  'product-reflection': '商品倒影',
  heroTitle: '主标题',
  title: '标题',
  subtitle: '中文标题',
  label: '标签',
  badge: '徽章',
  footer: '底部品牌语',
  sellingPoint: '卖点',
  sellingPointEn: '英文卖点',
  name: '商品名',
  slogan: '品牌口号',
  intro: '商品介绍',
  price: '价格',
  panel: '文字底板',
  icon: '装饰图标',
  glow: '文字光晕',
  background: '背景',
}
const TYPE_LABELS: Record<PosterElement['type'], string> = {
  text: '文字',
  image: '图片',
  shape: '形状',
}
const geometryFields: GeometryField[] = [
  { key: 'x', label: '横向位置' },
  { key: 'y', label: '纵向位置' },
  { key: 'width', label: '宽度' },
  { key: 'height', label: '高度' },
]

const working = ref<PosterDocument>(clone(props.document))
const selectedId = ref<string | null>(null)
const history = ref<PosterDocument[]>([])
const future = ref<PosterDocument[]>([])
const guides = ref<Guide[]>([])
const layersOpen = ref(false)
const cropOpen = ref(false)
const draggingLayerId = ref<string | null>(null)
const dragOverLayerId = ref<string | null>(null)
const exporting = ref(false)
const error = ref('')
const canvasRef = ref<HTMLElement | null>(null)
const scale = computed(() => Math.min(0.4, 540 / working.value.canvas.height))
const selected = computed(() => working.value.elements.find((item) => item.id === selectedId.value) ?? null)
const selectedFontId = computed(() => resolveFontId(selected.value?.fontFamily))
const orderedLayers = computed(() => [...working.value.elements].sort((a, b) => b.zIndex - a.zIndex))
const overlappingLayers = computed(() => {
  if (!selected.value) return []
  const activeBounds = rotatedBounds(selected.value)
  return working.value.elements
    .filter((element) => (
      element.id !== selected.value?.id
      && overlaps(activeBounds, rotatedBounds(element))
    ))
    .sort((a, b) => b.zIndex - a.zIndex)
})

watch(() => worksState.assetUrls, (urls) => {
  if (!urls) return
  replaceAssetUrls(working.value, urls)
  for (const snapshot of [...history.value, ...future.value]) replaceAssetUrls(snapshot, urls)
}, { flush: 'sync' })

watch(() => props.document, (value) => {
  // Our own edits are also emitted back through the parent. Only replace local
  // state when the parent supplied a genuinely different document.
  if (JSON.stringify(value) === JSON.stringify(working.value)) return
  working.value = clone(value)
  normalizeTextElements(working.value.elements)
  selectedId.value = null
  history.value = []
  future.value = []
  guides.value = []
})

function publish() { emit('update:document', clone(working.value)) }
function checkpoint() {
  history.value.push(clone(working.value))
  if (history.value.length > 40) history.value.shift()
  future.value = []
}
function undo() {
  const previous = history.value.pop()
  if (!previous) return
  future.value.push(clone(working.value))
  working.value = previous
  publish()
}
function redo() {
  const next = future.value.pop()
  if (!next) return
  history.value.push(clone(working.value))
  working.value = next
  publish()
}

function selectLayer(id: string) {
  selectedId.value = id
}

function layerLabel(element: PosterElement) {
  const role = element.role || ''
  const suffixMatch = role.match(/^(.*)-(shadow|emboss)$/)
  const baseRole = suffixMatch?.[1] ?? role
  const suffix = suffixMatch?.[2] === 'shadow' ? '阴影' : suffixMatch?.[2] === 'emboss' ? '投影' : ''
  const base = ROLE_LABELS[baseRole] || (element.type === 'text' ? '文字' : element.type === 'image' ? '图片' : '形状')
  const content = element.type === 'text' ? String(element.content || '').replace(/\s+/g, ' ').trim() : ''
  const detail = content ? ` · ${content.length > 12 ? `${content.slice(0, 12)}…` : content}` : ''
  return `${base}${suffix}${detail}`
}

function layerTypeLabel(type: PosterElement['type']) {
  return TYPE_LABELS[type]
}

function isTitleElement(element: PosterElement | null) {
  if (!element || element.type !== 'text') return false
  const role = String(element.role || '').replace(/-(?:shadow|emboss)$/, '')
  return TITLE_ROLES.has(role)
}

function isJustifiedLine(element: PosterElement, index: number) {
  if (element.lineAlignments) return element.lineAlignments[index] === 'justify'
  return !!element.lineSpacings
}

function snapTargets(axis: Guide['axis'], ignoredId: string) {
  const values = axis === 'x'
    ? [0, working.value.canvas.width / 2, working.value.canvas.width]
    : [0, working.value.canvas.height / 2, working.value.canvas.height]
  for (const element of working.value.elements) {
    if (element.id === ignoredId) continue
    if (axis === 'x') {
      values.push(element.x, element.x + element.width / 2, element.x + element.width)
    } else {
      values.push(element.y, element.y + element.height / 2, element.y + element.height)
    }
  }
  return values
}

function snapCoordinate(start: number, size: number, targets: number[]) {
  const anchors = [start, start + size / 2, start + size]
  let bestDelta = SNAP_THRESHOLD + 1
  let guidePosition: number | null = null
  for (const target of targets) {
    for (const anchor of anchors) {
      const delta = target - anchor
      if (Math.abs(delta) < Math.abs(bestDelta)) {
        bestDelta = delta
        guidePosition = target
      }
    }
  }
  return Math.abs(bestDelta) <= SNAP_THRESHOLD && guidePosition !== null
    ? { value: start + bestDelta, guide: guidePosition }
    : { value: start, guide: null }
}

function syncGuides(xGuide: number | null, yGuide: number | null) {
  guides.value = [
    ...(xGuide === null ? [] : [{ axis: 'x' as const, position: xGuide }]),
    ...(yGuide === null ? [] : [{ axis: 'y' as const, position: yGuide }]),
  ]
}

function guideStyle(guide: Guide) {
  const canvasWidth = working.value.canvas.width * scale.value
  const canvasHeight = working.value.canvas.height * scale.value
  if (guide.axis === 'x') {
    return {
      left: `${Math.min(canvasWidth - 1, guide.position * scale.value)}px`,
      top: '0',
      width: '1px',
      height: `${canvasHeight}px`,
    }
  }
  return {
    left: '0',
    top: `${Math.min(canvasHeight - 1, guide.position * scale.value)}px`,
    width: `${canvasWidth}px`,
    height: '1px',
  }
}

function rotatedBounds(element: PosterElement) {
  const angle = Number(element.rotation || 0) * Math.PI / 180
  const cosine = Math.abs(Math.cos(angle))
  const sine = Math.abs(Math.sin(angle))
  const halfWidth = (element.width * cosine + element.height * sine) / 2
  const halfHeight = (element.width * sine + element.height * cosine) / 2
  const centerX = element.x + element.width / 2
  const centerY = element.y + element.height / 2
  return {
    left: centerX - halfWidth,
    right: centerX + halfWidth,
    top: centerY - halfHeight,
    bottom: centerY + halfHeight,
  }
}

function overlaps(
  first: { left: number; right: number; top: number; bottom: number },
  second: { left: number; right: number; top: number; bottom: number },
) {
  const width = Math.min(first.right, second.right) - Math.max(first.left, second.left)
  const height = Math.min(first.bottom, second.bottom) - Math.max(first.top, second.top)
  return width > 0.5 && height > 0.5
}

function pointInsideElement(event: PointerEvent, element: PosterElement) {
  const canvas = canvasRef.value
  if (!canvas) return false
  const bounds = canvas.getBoundingClientRect()
  const x = (event.clientX - bounds.left) / scale.value
  const y = (event.clientY - bounds.top) / scale.value
  const angle = -Number(element.rotation || 0) * Math.PI / 180
  const centerX = element.x + element.width / 2
  const centerY = element.y + element.height / 2
  const dx = x - centerX
  const dy = y - centerY
  const localX = dx * Math.cos(angle) - dy * Math.sin(angle)
  const localY = dx * Math.sin(angle) + dy * Math.cos(angle)
  return Math.abs(localX) <= element.width / 2 && Math.abs(localY) <= element.height / 2
}

function beginElementInteraction(event: PointerEvent, hitElement: PosterElement) {
  if (event.button !== 0) return
  const active = selected.value
  if (
    active
    && active.id !== hitElement.id
    && pointInsideElement(event, active)
  ) {
    startDrag(event, active)
    return
  }
  startDrag(event, hitElement)
}

function startDrag(event: PointerEvent, element: PosterElement) {
  const control = event.target as HTMLElement
  if (control.dataset.resize || control.dataset.rotate) return
  event.preventDefault()
  selectedId.value = element.id
  const startX = event.clientX
  const startY = event.clientY
  const originX = element.x
  const originY = element.y
  let changed = false
  const move = (next: PointerEvent) => {
    const rawX = originX + (next.clientX - startX) / scale.value
    const rawY = originY + (next.clientY - startY) / scale.value
    const snappedX = snapCoordinate(
      rawX, element.width, snapTargets('x', element.id),
    )
    const snappedY = snapCoordinate(
      rawY, element.height, snapTargets('y', element.id),
    )
    const x = Math.round(Math.max(0, Math.min(
      working.value.canvas.width - element.width,
      snappedX.value,
    )))
    const y = Math.round(Math.max(0, Math.min(
      working.value.canvas.height - element.height,
      snappedY.value,
    )))
    if (!changed && (x !== originX || y !== originY)) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    element.x = x
    element.y = y
    syncGuides(snappedX.guide, snappedY.guide)
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    window.removeEventListener('pointercancel', end)
    guides.value = []
    if (changed) publish()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', end)
}

function startResize(
  event: PointerEvent,
  element: PosterElement,
  direction: ResizeDirection,
) {
  event.preventDefault()
  event.stopPropagation()
  selectedId.value = element.id
  const startX = event.clientX
  const startY = event.clientY
  const originX = element.x
  const originY = element.y
  const originWidth = element.width
  const originHeight = element.height
  const rotation = Number(element.rotation || 0) * Math.PI / 180
  const cosine = Math.cos(rotation)
  const sine = Math.sin(rotation)
  let changed = false
  const move = (next: PointerEvent) => {
    const deltaX = (next.clientX - startX) / scale.value
    const deltaY = (next.clientY - startY) / scale.value
    const localX = deltaX * cosine + deltaY * sine
    const localY = -deltaX * sine + deltaY * cosine
    const movesWest = direction.includes('w')
    const movesEast = direction.includes('e')
    const movesNorth = direction.includes('n')
    const movesSouth = direction.includes('s')
    const leftDelta = movesWest ? localX : 0
    const rightDelta = movesEast ? localX : 0
    const topDelta = movesNorth ? localY : 0
    const bottomDelta = movesSouth ? localY : 0
    const width = Math.round(Math.max(
      MIN_ELEMENT_SIZE,
      Math.min(
        working.value.canvas.width,
        originWidth + rightDelta - leftDelta,
      ),
    ))
    const height = Math.round(Math.max(
      MIN_ELEMENT_SIZE,
      Math.min(
        working.value.canvas.height,
        originHeight + bottomDelta - topDelta,
      ),
    ))
    const centerLocalX = (leftDelta + rightDelta) / 2
    const centerLocalY = (topDelta + bottomDelta) / 2
    const centerDeltaX = centerLocalX * cosine - centerLocalY * sine
    const centerDeltaY = centerLocalX * sine + centerLocalY * cosine
    const centerX = originX + originWidth / 2 + centerDeltaX
    const centerY = originY + originHeight / 2 + centerDeltaY
    const x = Math.round(Math.max(
      0,
      Math.min(working.value.canvas.width - width, centerX - width / 2),
    ))
    const y = Math.round(Math.max(
      0,
      Math.min(working.value.canvas.height - height, centerY - height / 2),
    ))
    if (!changed && (width !== originWidth || height !== originHeight)) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    element.x = x
    element.y = y
    element.width = width
    element.height = height
    if (element.type === 'text') fitTextElementToBox(element)
    guides.value = []
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    window.removeEventListener('pointercancel', end)
    guides.value = []
    if (changed) publish()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', end)
}

function startRotate(event: PointerEvent, element: PosterElement) {
  event.preventDefault()
  event.stopPropagation()
  selectedId.value = element.id
  const bounds = canvasRef.value?.getBoundingClientRect()
  if (!bounds) return
  const centerX = bounds.left + (element.x + element.width / 2) * scale.value
  const centerY = bounds.top + (element.y + element.height / 2) * scale.value
  const startAngle = Math.atan2(
    event.clientY - centerY,
    event.clientX - centerX,
  ) * 180 / Math.PI
  const initialRotation = Number(element.rotation || 0)
  let changed = false
  const move = (next: PointerEvent) => {
    const angle = Math.atan2(
      next.clientY - centerY,
      next.clientX - centerX,
    ) * 180 / Math.PI
    let rotation = initialRotation + angle - startAngle
    if (next.shiftKey) rotation = Math.round(rotation / 15) * 15
    rotation = ((rotation + 180) % 360 + 360) % 360 - 180
    rotation = Math.round(rotation * 10) / 10
    if (!changed && rotation !== initialRotation) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    element.rotation = rotation
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    window.removeEventListener('pointercancel', end)
    if (changed) publish()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
  window.addEventListener('pointercancel', end)
}

function normalizeRotation(value: number) {
  const wrapped = ((value + 180) % 360 + 360) % 360 - 180
  return Math.round(wrapped * 10) / 10
}

function editField(key: keyof PosterElement, value: string) {
  if (!selected.value) return
  const numeric = ['x', 'y', 'width', 'height', 'fontSize', 'rotation'].includes(key)
  const parsedValue = numeric ? Number(value) : value
  const nextValue = key === 'rotation' && Number.isFinite(parsedValue)
    ? normalizeRotation(Number(parsedValue))
    : parsedValue
  if ((selected.value as Record<string, unknown>)[key] === nextValue) return
  if (
    numeric
    && (!Number.isFinite(nextValue) || (key !== 'rotation' && Number(nextValue) < 0))
  ) return
  checkpoint()
  if (key === 'fontFamily') {
    if (isTitleElement(selected.value)) {
      ;(selected.value as Record<string, unknown>).fontFamily = nextValue
      ;(selected.value as Record<string, unknown>).fontSelection = 'manual'
    } else {
      for (const element of working.value.elements) {
        if (element.type !== 'text' || isTitleElement(element)) continue
        element.fontFamily = String(nextValue)
        element.fontSelection = 'manual'
      }
    }
  } else {
    ;(selected.value as Record<string, unknown>)[key] = nextValue
  }
  if (selected.value.type === 'text') {
    if (key === 'fontFamily' && !isTitleElement(selected.value)) {
      for (const element of working.value.elements) {
        if (element.type === 'text' && !isTitleElement(element)) {
          fitTextElementToBox(element)
        }
      }
    } else {
      fitTextElementToBox(selected.value)
    }
  }
  publish()
}
function removeLayer(id: string) {
  if (!working.value.elements.some((item) => item.id === id)) return
  checkpoint()
  working.value.elements = working.value.elements.filter((item) => item.id !== id)
  if (selectedId.value === id) selectedId.value = null
  publish()
}

function removeSelected() {
  if (selectedId.value) removeLayer(selectedId.value)
}

function imageCropStyle(element: PosterElement) {
  const crop = element.crop ?? { x: 0, y: 0, width: 1, height: 1 }
  const width = Math.max(0.01, Math.min(1, Number(crop.width)))
  const height = Math.max(0.01, Math.min(1, Number(crop.height)))
  const x = Math.max(0, Math.min(1 - width, Number(crop.x)))
  const y = Math.max(0, Math.min(1 - height, Number(crop.y)))
  return {
    width: `${100 / width}%`,
    height: `${100 / height}%`,
    left: `${-(x / width) * 100}%`,
    top: `${-(y / height) * 100}%`,
  }
}

function applyImageCrop(crop: { x: number; y: number; width: number; height: number }) {
  if (!selected.value || selected.value.type !== 'image') return
  checkpoint()
  selected.value.crop = crop
  cropOpen.value = false
  publish()
}

function restoreFullImage() {
  if (!selected.value || selected.value.type !== 'image') return
  checkpoint()
  delete selected.value.crop
  publish()
}

function startLayerDrag(event: DragEvent, id: string) {
  draggingLayerId.value = id
  dragOverLayerId.value = null
  selectedId.value = id
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', id)
  }
}

function dragOverLayer(event: DragEvent, id: string) {
  if (!draggingLayerId.value || draggingLayerId.value === id) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dragOverLayerId.value = id
}

function dropLayer(event: DragEvent, targetId: string) {
  event.preventDefault()
  const sourceId = draggingLayerId.value
  draggingLayerId.value = null
  dragOverLayerId.value = null
  if (!sourceId || sourceId === targetId) return

  const layers = [...orderedLayers.value]
  const sourceIndex = layers.findIndex((item) => item.id === sourceId)
  if (sourceIndex < 0) return
  const [moved] = layers.splice(sourceIndex, 1)
  const targetIndex = layers.findIndex((item) => item.id === targetId)
  if (!moved || targetIndex < 0) return

  checkpoint()
  layers.splice(targetIndex, 0, moved)
  const highest = layers.length
  layers.forEach((item, index) => {
    item.zIndex = highest - index
  })
  publish()
}

function finishLayerDrag() {
  draggingLayerId.value = null
  dragOverLayerId.value = null
}

function onKeydown(event: KeyboardEvent) {
  const target = event.target
  if (target instanceof HTMLElement && target.matches('input, textarea, select, [contenteditable="true"]')) return
  if ((event.key === 'Delete' || event.key === 'Backspace') && selectedId.value) {
    event.preventDefault()
    removeSelected()
    return
  }
  if (!(event.ctrlKey || event.metaKey)) return
  if (event.key.toLowerCase() === 'z') {
    event.preventDefault()
    if (event.shiftKey) redo()
    else undo()
  } else if (event.key.toLowerCase() === 'y') {
    event.preventDefault()
    redo()
  }
}

function documentImageUrls(document: PosterDocument): string[] {
  const urls = document.elements
    .filter((element) => element.type === 'image')
    .map((element) => element.src)
  return [document.canvas.backgroundImage, ...urls].filter((url): url is string => !!url)
}

function save() {
  const retained = new Set([...history.value, ...future.value].flatMap(documentImageUrls))
  for (const url of documentImageUrls(working.value)) retained.delete(url)
  requestSave(working.value, [...retained])
}

async function download() {
  exporting.value = true
  error.value = ''
  try {
    const blob = await renderPoster(working.value)
    const link = window.document.createElement('a')
    link.href = URL.createObjectURL(blob)
    const productName = (working.value.productName || '商品').trim()
      .replace(/[\\/:*?"<>|]/g, '-')
      .replace(/\s+/g, ' ')
    link.download = `智绘商品-${productName}.png`
    link.click()
    URL.revokeObjectURL(link.href)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '导出失败'
  } finally {
    exporting.value = false
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  void document.fonts?.ready.then(() => {
    normalizeTextElements(working.value.elements)
    publish()
  })
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="grid w-full gap-5 xl:grid-cols-[minmax(0,1fr)_280px]">
    <div class="min-w-0">
      <div class="mb-3 flex items-center justify-between">
        <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">图层编辑器</p>
        <div class="flex gap-2">
          <button class="btn-rect px-3 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-35" :disabled="!history.length" title="撤销（Ctrl+Z）" @click="undo">撤销</button>
          <button class="btn-rect px-3 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-35" :disabled="!future.length" title="重做（Ctrl+Shift+Z）" @click="redo">重做</button>
          <button
            class="bg-sage px-3 py-1 text-xs text-paper rounded-md transition-colors hover:bg-moss disabled:cursor-not-allowed disabled:opacity-50"
            :disabled="worksState.saving"
            @click="save"
          >
            {{ worksState.saving ? '保存中…' : isDirty ? '保存作品' : '已保存 ✓' }}
          </button>
          <button class="btn-cta px-3 py-1 text-xs" :disabled="exporting" @click="download">
            {{ exporting ? '导出中…' : '导出 PNG' }}
          </button>
        </div>
      </div>
      <div class="flex justify-center overflow-auto bg-warm-100 p-4">
        <div
          ref="canvasRef"
          class="relative shrink-0 overflow-hidden bg-white shadow-lg"
          :style="{
            width: `${working.canvas.width * scale}px`,
            height: `${working.canvas.height * scale}px`,
            backgroundColor: working.canvas.backgroundColor || '#fff',
            backgroundImage: working.canvas.backgroundImage ? `url(${assetUrl(working.canvas.backgroundImage)})` : 'none',
            backgroundSize: 'cover',
          }"
          @pointerdown.self="selectedId = null"
        >
          <div
            v-for="element in working.elements"
            :key="element.id"
            class="absolute cursor-move select-none"
            :style="{
              left: `${element.x * scale}px`, top: `${element.y * scale}px`,
              width: `${element.width * scale}px`, height: `${element.height * scale}px`,
              zIndex: element.zIndex, transform: `rotate(${element.rotation || 0}deg)`,
            }"
            @pointerdown="beginElementInteraction($event, element)"
          >
            <div
              v-if="element.type === 'shape' && element.shape === 'tech-corner'"
              class="relative pointer-events-none h-full w-full"
              :style="{ opacity: element.opacity ?? 1 }"
            >
              <span class="absolute left-0 top-0 h-1/3 w-1/3 border-l-2 border-t-2" :style="{ borderColor: element.fill }"></span>
              <span class="absolute right-0 top-0 h-1/3 w-1/3 border-r-2 border-t-2" :style="{ borderColor: element.fill }"></span>
              <span class="absolute bottom-0 left-0 h-1/3 w-1/3 border-b-2 border-l-2" :style="{ borderColor: element.fill }"></span>
              <span class="absolute bottom-0 right-0 h-1/3 w-1/3 border-b-2 border-r-2" :style="{ borderColor: element.fill }"></span>
              <span class="absolute left-1/2 top-1/2 h-[3px] w-[3px] -translate-x-1/2 -translate-y-1/2 rounded-full" :style="{ background: element.fill }"></span>
            </div>
            <div
              v-else-if="element.type === 'shape' && element.shape === 'soft-shadow'"
              class="pointer-events-none h-full w-full"
              :style="{
                background: element.fill || '#ffffff',
                opacity: element.opacity ?? 0.2,
                borderRadius: '50%',
                filter: `blur(${(element.blur || 20) * scale}px)`,
              }"
            ></div>
            <div
              v-else-if="element.type === 'shape'"
              class="pointer-events-none h-full w-full"
              :style="{
                background: element.fill || '#ffffff',
                opacity: element.opacity ?? 0.5,
                borderRadius: `${(element.radius || 0) * scale}px`,
              }"
            ></div>
            <div
              v-else-if="element.type === 'image'"
              class="pointer-events-none relative h-full w-full overflow-hidden"
            >
              <img
                :src="assetUrl(element.src)"
                alt="图层"
                class="absolute max-w-none"
                :style="{
                  ...imageCropStyle(element),
                  opacity: element.opacity ?? 1,
                  filter: element.blur ? `blur(${element.blur * scale}px)` : undefined,
                  transform: `${element.flipX ? 'scaleX(-1)' : ''} ${element.flipY ? 'scaleY(-1)' : ''}`.trim() || undefined,
                }"
              />
            </div>
            <div
              v-else-if="element.writingMode === 'vertical'"
              class="h-full w-full overflow-hidden whitespace-pre-wrap"
              :style="{
                fontSize: `${(element.fontSize || 40) * scale}px`,
                fontWeight: element.fontWeight || 400,
                fontFamily: fontStack(element.fontFamily),
                color: element.color || '#222',
                opacity: element.opacity ?? 1,
                writingMode: 'vertical-rl',
                textOrientation: 'upright',
                lineHeight: element.lineHeight ? `${element.lineHeight * scale}px` : undefined,
                textAlign: element.textAlign || 'left',
              }"
            >{{ element.content }}</div>
            <div
              v-else
              class="flex h-full w-full flex-col overflow-hidden leading-[1.18]"
              :style="{
                fontSize: `${(element.fontSize || 40) * scale}px`,
                fontWeight: element.fontWeight || 400,
                fontFamily: fontStack(element.fontFamily),
                color: element.color || '#222',
                opacity: element.opacity ?? 1,
                alignItems: element.textAlign === 'center' ? 'center' : element.textAlign === 'right' ? 'flex-end' : 'flex-start',
                justifyContent: element.verticalAlign === 'middle' ? 'center' : element.verticalAlign === 'bottom' ? 'flex-end' : 'flex-start',
              }"
            >
              <div
                v-for="(line, index) in (element.content || '').split('\n')"
                :key="index"
                class="w-full whitespace-pre"
                :class="isJustifiedLine(element, index)
                  ? (line.length > 1 ? 'flex justify-between' : 'flex justify-center')
                  : ''"
                :style="{
                  textAlign: element.textAlign || 'left',
                  letterSpacing: isJustifiedLine(element, index)
                    ? undefined
                    : `${(element.lineSpacings?.[index] ?? element.letterSpacing ?? 0) * scale}px`,
                  lineHeight: element.lineHeight ? `${element.lineHeight * scale}px` : undefined,
                }"
              >
                <template v-if="isJustifiedLine(element, index)">
                  <span v-for="(character, characterIndex) in line.split('')" :key="characterIndex">{{ character }}</span>
                </template>
                <template v-else>{{ line }}</template>
              </div>
            </div>
          </div>
          <div
            v-if="selected"
            data-resize="true"
            class="pointer-events-none absolute outline outline-2 outline-sage"
            :style="{
              left: `${selected.x * scale}px`,
              top: `${selected.y * scale}px`,
              width: `${selected.width * scale}px`,
              height: `${selected.height * scale}px`,
              zIndex: 100000,
              transform: `rotate(${selected.rotation || 0}deg)`,
            }"
          >
            <span class="absolute left-1/2 top-0 h-6 w-px -translate-x-1/2 -translate-y-full bg-sage/80"></span>
            <button
              v-for="handle in RESIZE_HANDLES"
              :key="handle.direction"
              data-resize="true"
              class="pointer-events-auto absolute h-3.5 w-3.5 rounded-full border-2 border-sage bg-white shadow-sm"
              :class="handle.className"
              :aria-label="`${handle.direction} 方向伸缩`"
              @pointerdown.stop="startResize($event, selected, handle.direction)"
            ></button>
            <button
              data-rotate="true"
              class="pointer-events-auto absolute left-1/2 top-0 flex h-4 w-4 -translate-x-1/2 -translate-y-[calc(100%+1.5rem)] items-center justify-center rounded-full border-2 border-sage bg-white text-[10px] text-sage shadow-sm cursor-grab active:cursor-grabbing"
              aria-label="旋转图层，按住 Shift 以 15 度吸附"
              @pointerdown.stop="startRotate($event, selected)"
            >↻</button>
          </div>
          <div
            v-for="(guide, index) in guides"
            :key="`${guide.axis}-${index}`"
            class="pointer-events-none absolute z-[9999] bg-sage/90"
            :style="guideStyle(guide)"
          ></div>
        </div>
      </div>
      <p v-if="error" class="mt-2 text-sm text-red-700">{{ error }}</p>
      <p v-if="worksState.error" class="mt-2 text-sm text-red-700">{{ worksState.error }}</p>
    </div>

    <aside class="border border-warm-300 bg-paper p-4">
      <template v-if="selected">
        <div class="mb-4 flex items-center justify-between">
          <div>
            <h3 class="font-display text-lg">图层属性</h3>
            <p class="mt-1 max-w-[210px] truncate text-[11px] text-ink-faint">{{ layerLabel(selected) }}</p>
            <p
              v-if="selected.type === 'text' && selected.textFit && !selected.textFit.fits"
              class="mt-1 text-[10px] text-red-700"
            >
              文字仍超出 JSON 框，请扩大文本框或减少内容
            </p>
          </div>
          <button
            class="rounded border border-red-300 px-2.5 py-1.5 text-xs text-red-700 transition-colors hover:bg-red-50"
            title="删除当前图层（Delete / Backspace，可撤销）"
            @click="removeSelected"
          >
            删除图层
          </button>
        </div>
        <div class="mb-4 border border-warm-300 bg-warm-100/60 p-3">
          <div class="flex items-center justify-between">
            <h4 class="font-display text-sm">重叠组分</h4>
            <span class="font-mono text-[10px] text-ink-faint">{{ overlappingLayers.length }}</span>
          </div>
          <p v-if="!overlappingLayers.length" class="mt-2 text-[10px] text-ink-faint">
            当前图层没有重叠的其它组分
          </p>
          <div v-else class="mt-2 space-y-1">
            <button
              v-for="layer in overlappingLayers"
              :key="layer.id"
              type="button"
              class="flex w-full items-center gap-2 border border-warm-300 bg-paper px-2 py-1.5 text-left text-[11px] hover:border-ink"
              @click="selectLayer(layer.id)"
            >
              <span class="min-w-0 flex-1 truncate">{{ layerLabel(layer) }}</span>
              <span class="font-mono text-[9px] text-ink-faint">z{{ layer.zIndex }}</span>
            </button>
          </div>
        </div>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          文字<input class="field-input mt-1" :value="selected.content" @change="editField('content', ($event.target as HTMLInputElement).value)" />
        </label>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          字号<input class="field-input mt-1" type="number" :value="selected.fontSize" @change="editField('fontSize', ($event.target as HTMLInputElement).value)" />
        </label>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          字体
          <select
            class="field-input mt-1"
            :value="selectedFontId"
            @change="editField('fontFamily', ($event.target as HTMLSelectElement).value)"
          >
            <optgroup v-for="group in FONT_GROUPS" :key="group.id" :label="group.label">
              <option v-for="font in group.fonts" :key="`${group.id}-${font.id}`" :value="font.id">
                {{ font.label }} · {{ font.description }}
              </option>
            </optgroup>
          </select>
        </label>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          颜色<input class="mt-1 h-9 w-full" type="color" :value="selected.color?.slice(0, 7) || '#222222'" @change="editField('color', ($event.target as HTMLInputElement).value)" />
        </label>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          文字方向
          <select class="field-input mt-1" :value="selected.writingMode || 'horizontal'" @change="editField('writingMode', ($event.target as HTMLSelectElement).value)">
            <option value="horizontal">横排</option>
            <option value="vertical">中文竖排</option>
          </select>
        </label>
        <div v-if="selected.type === 'image'" class="mb-3 flex gap-2">
          <button class="btn-rect flex-1 justify-center px-3 py-1.5 text-xs" @click="cropOpen = true">
            剪裁图片
          </button>
          <button
            v-if="selected.crop"
            class="px-2 py-1 text-xs text-ink-faint hover:text-ink"
            @click="restoreFullImage"
          >恢复完整图片</button>
        </div>
        <label class="mb-3 block text-xs text-ink-soft">
          旋转角度
          <input class="field-input mt-1" type="number" step="0.1" :value="selected.rotation || 0" @change="editField('rotation', ($event.target as HTMLInputElement).value)" />
        </label>
        <div class="grid grid-cols-2 gap-2">
          <label v-for="field in geometryFields" :key="field.key" class="text-xs text-ink-soft">
            {{ field.label }}<input class="field-input mt-1" type="number" :value="selected[field.key]" @change="editField(field.key, ($event.target as HTMLInputElement).value)" />
          </label>
        </div>
      </template>
      <p v-else class="text-sm text-ink-faint">点击画布中的对象，或展开图层列表进行编辑。</p>

      <div class="mt-6 border-t border-warm-300 pt-4">
        <button
          class="flex w-full items-center justify-between text-left"
          :aria-expanded="layersOpen"
          @click="layersOpen = !layersOpen"
        >
          <span class="font-display text-lg">图层</span>
          <span class="flex items-center gap-2 text-xs text-ink-faint">
            {{ orderedLayers.length }}
            <span class="transition-transform" :class="layersOpen ? 'rotate-180' : ''">⌄</span>
          </span>
        </button>
        <div v-if="layersOpen" class="mt-3 space-y-1">
          <p class="pb-1 text-[10px] text-ink-faint">拖动调整顺序；点击右侧 × 删除，Ctrl+Z 可撤销</p>
          <div
            v-for="element in orderedLayers"
            :key="element.id"
            draggable="true"
            class="group flex w-full cursor-grab items-center gap-2 border px-2 py-2 text-left text-xs active:cursor-grabbing"
            :class="[
              selectedId === element.id ? 'border-ink bg-warm-100' : 'border-warm-300 bg-paper',
              dragOverLayerId === element.id ? 'border-t-2 border-t-sage' : '',
              draggingLayerId === element.id ? 'opacity-45' : '',
            ]"
            @dragstart="startLayerDrag($event, element.id)"
            @dragover="dragOverLayer($event, element.id)"
            @drop="dropLayer($event, element.id)"
            @dragend="finishLayerDrag"
          >
            <button
              class="flex min-w-0 flex-1 items-center gap-2 text-left"
              @click="selectLayer(element.id)"
            >
              <span class="shrink-0 text-ink-faint" aria-hidden="true">⋮⋮</span>
              <span class="min-w-0 flex-1 truncate" :title="layerLabel(element)">{{ layerLabel(element) }}</span>
              <span class="shrink-0 text-[10px] text-ink-faint">{{ layerTypeLabel(element.type) }}</span>
            </button>
            <button
              type="button"
              draggable="false"
              class="shrink-0 rounded px-1.5 py-0.5 text-sm leading-none text-ink-faint opacity-60 transition hover:bg-red-50 hover:text-red-700 group-hover:opacity-100"
              :aria-label="`删除${layerLabel(element)}`"
              title="删除图层（可撤销）"
              @pointerdown.stop
              @click.stop="removeLayer(element.id)"
            >×</button>
          </div>
        </div>
      </div>
    </aside>

    <ImageCropDialog
      v-if="selected?.type === 'image'"
      :open="cropOpen"
      :src="assetUrl(selected.src)"
      :crop="selected.crop"
      @close="cropOpen = false"
      @apply="applyImageCrop"
    />
  </div>
</template>
