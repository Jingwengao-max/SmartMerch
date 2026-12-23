<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { replaceAssetUrls } from '@/services/worksApi'
import {
  assetUrl,
  renderEditorBackground,
  renderPoster,
  uploadEditorAsset,
  type PosterDocument,
  type PosterElement,
} from '@/services/posterApi'
import { FONT_GROUPS, fontStack, resolveFontId } from '@/data/fonts'
import {
  POSTER_ROLE_OPTIONS,
  normalizePosterRole,
  posterRoleLabel,
} from '@/data/posterRoles'
import { useWorks } from '@/composables/useWorks'
import {
  fitTextElementToBox,
  normalizeTextElements,
  reflowTextElementToBox,
  textEditValue,
} from '@/utils/textBox'
import { copyLayer, pasteLayer } from '@/utils/layerClipboard'
import { resizeRotatedBox, type ResizeDirection } from '@/utils/layerGeometry'
import ImageCropDialog from './ImageCropDialog.vue'
import { BACKGROUND_TEXTURES } from '@/utils/backgroundTexture'

const props = defineProps<{ document: PosterDocument }>()
const emit = defineEmits<{ 'update:document': [value: PosterDocument] }>()
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const { state: worksState, isDirty, requestSave } = useWorks()

type Guide = { axis: 'x' | 'y'; position: number }
type GeometryField = { key: 'x' | 'y' | 'width' | 'height'; label: string }
type CanvasTexture = NonNullable<PosterDocument['canvas']['backgroundTexture']>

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
const textureBusy = ref(false)
const error = ref('')
const canvasRef = ref<HTMLElement | null>(null)
const scale = computed(() => Math.min(0.4, 500 / working.value.canvas.height))
const selected = computed(() => working.value.elements.find((item) => item.id === selectedId.value) ?? null)
const selectedFontId = computed(() => resolveFontId(selected.value?.fontFamily))
const canvasBackgroundColor = computed(() => (
  working.value.canvas.backgroundColor || '#ffffff'
))
const canvasBackgroundTexture = computed(() => (
  working.value.canvas.backgroundTexture || 'none'
))
const canvasTextureIntensity = computed(() => Number(
  working.value.canvas.backgroundTextureIntensity ?? 0.12,
))
const canvasTextureScale = computed(() => Number(
  working.value.canvas.backgroundTextureScale ?? 1,
))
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
let liveEditKey = ''
let liveEditAt = 0
function checkpointLive(key: string) {
  const now = Date.now()
  if (liveEditKey !== key || now - liveEditAt > 700) checkpoint()
  liveEditKey = key
  liveEditAt = now
}
function finishLiveEdit() {
  liveEditKey = ''
  liveEditAt = 0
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
  const roleLabel = posterRoleLabel(baseRole)
  const base = ROLE_LABELS[baseRole]
    || (roleLabel !== baseRole
      ? roleLabel
      : element.type === 'text'
        ? '文字'
        : element.type === 'image'
          ? '图片'
          : '形状')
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
    const x = Math.round(Math.max(
      -element.width / 2,
      Math.min(
      working.value.canvas.width - element.width / 2,
      snappedX.value,
      ),
    ))
    const y = Math.round(Math.max(
      -element.height / 2,
      Math.min(
      working.value.canvas.height - element.height / 2,
      snappedY.value,
      ),
    ))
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
    const [rawX, rawY, rawWidth, rawHeight] = resizeRotatedBox({
      box: [originX, originY, originWidth, originHeight],
      direction,
      localDeltaX: localX,
      localDeltaY: localY,
      rotation: Number(element.rotation || 0),
      minWidth: MIN_ELEMENT_SIZE,
      minHeight: MIN_ELEMENT_SIZE,
      centerBounds: {
        width: working.value.canvas.width,
        height: working.value.canvas.height,
      },
    })
    const x = Math.round(rawX)
    const y = Math.round(rawY)
    const width = Math.round(rawWidth)
    const height = Math.round(rawHeight)
    if (!changed && (
      x !== originX
      || y !== originY
      || width !== originWidth
      || height !== originHeight
    )) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    element.x = x
    element.y = y
    element.width = width
    element.height = height
    if (element.type === 'text') {
      const reflowAxisChanged = element.writingMode === 'vertical'
        ? height !== originHeight
        : width !== originWidth
      if (reflowAxisChanged) reflowTextElementToBox(element)
      else fitTextElementToBox(element)
    }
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
  const numeric = [
    'x', 'y', 'width', 'height', 'fontSize', 'fontWeight', 'rotation',
    'zIndex', 'opacity', 'radius', 'blur', 'lineHeight', 'letterSpacing',
  ].includes(key)
  const boolean = ['flipX', 'flipY'].includes(key)
  let nextValue: string | number | boolean = numeric
    ? Number(value)
    : boolean
      ? value === 'true'
      : value
  if (key === 'rotation' && typeof nextValue === 'number' && Number.isFinite(nextValue)) {
    nextValue = normalizeRotation(nextValue)
  }
  if ((selected.value as Record<string, unknown>)[key] === nextValue) return
  if (
    numeric
    && (
      !Number.isFinite(Number(nextValue))
      || (['width', 'height', 'fontSize', 'zIndex', 'radius', 'blur', 'lineHeight', 'letterSpacing'].includes(key)
        && Number(nextValue) < 0)
    )
  ) return
  if (key === 'opacity') {
    nextValue = Math.max(0, Math.min(1, Number(nextValue)))
  }
  checkpointLive(`${selected.value.id}:${String(key)}`)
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
  } else if (key === 'content') {
    selected.value.sourceContent = String(nextValue)
    selected.value.autoReflow = true
    selected.value.content = String(nextValue)
  } else {
    ;(selected.value as Record<string, unknown>)[key] = nextValue
  }
  if (key === 'fontSize' && typeof nextValue === 'number') {
    selected.value.preferredFontSize = nextValue
  } else if (key === 'lineHeight' && typeof nextValue === 'number') {
    selected.value.preferredLineHeight = nextValue
  } else if (key === 'letterSpacing' && typeof nextValue === 'number') {
    selected.value.preferredLetterSpacing = nextValue
  }
  if (selected.value.type === 'text') {
    if (key === 'fontFamily' && !isTitleElement(selected.value)) {
      for (const element of working.value.elements) {
        if (element.type === 'text' && !isTitleElement(element)) {
          reflowTextElementToBox(element)
        }
      }
    } else if (
      ['content', 'fontFamily', 'fontSize', 'fontWeight', 'textAlign', 'writingMode']
        .includes(String(key))
      || (key === 'width' && selected.value.writingMode !== 'vertical')
      || (key === 'height' && selected.value.writingMode === 'vertical')
    ) {
      reflowTextElementToBox(selected.value)
    } else if (
      ['width', 'height', 'lineHeight', 'letterSpacing'].includes(String(key))
    ) {
      fitTextElementToBox(selected.value)
    }
  }
  publish()
}

let textureTimer: number | null = null
let textureRequest = 0
let textureBurstStarted = false
let backgroundColorTimer: number | null = null
let backgroundColorBurstStarted = false

function textureSignature() {
  return [
    working.value.canvas.width,
    working.value.canvas.height,
    working.value.canvas.backgroundColor,
    working.value.canvas.backgroundTexture,
    working.value.canvas.backgroundTextureIntensity,
    working.value.canvas.backgroundTextureScale,
  ].join('|')
}

async function regenerateCanvasBackground() {
  const request = ++textureRequest
  const texture = canvasBackgroundTexture.value
  const signature = textureSignature()
  if (texture === 'none') {
    delete working.value.canvas.backgroundImage
    textureBusy.value = false
    publish()
    return
  }
  textureBusy.value = true
  error.value = ''
  try {
    const result = await renderEditorBackground({
      width: working.value.canvas.width,
      height: working.value.canvas.height,
      color: canvasBackgroundColor.value,
      texture,
      intensity: canvasTextureIntensity.value,
      scale: canvasTextureScale.value,
      token: working.value.id,
    })
    if (request !== textureRequest || signature !== textureSignature()) return
    working.value.canvas.backgroundImage = result.url
    publish()
  } catch (reason) {
    if (request === textureRequest) {
      error.value = reason instanceof Error ? reason.message : '背景纹理更新失败'
    }
  } finally {
    if (request === textureRequest) textureBusy.value = false
  }
}

function editCanvasBackgroundColor(value: string) {
  if (working.value.canvas.backgroundColor === value) return
  if (!backgroundColorBurstStarted) {
    checkpoint()
    backgroundColorBurstStarted = true
  }
  working.value.canvas.backgroundColor = value
  publish()
  if (backgroundColorTimer !== null) window.clearTimeout(backgroundColorTimer)
  backgroundColorTimer = window.setTimeout(() => {
    backgroundColorTimer = null
    backgroundColorBurstStarted = false
    void regenerateCanvasBackground()
  }, 220)
}

function finishCanvasBackgroundColor() {
  if (backgroundColorTimer !== null) {
    window.clearTimeout(backgroundColorTimer)
    backgroundColorTimer = null
  }
  backgroundColorBurstStarted = false
  void regenerateCanvasBackground()
}

function setCanvasBackgroundTexture(texture: CanvasTexture) {
  if (canvasBackgroundTexture.value === texture) return
  checkpoint()
  if (textureTimer !== null) {
    window.clearTimeout(textureTimer)
    textureTimer = null
  }
  textureBurstStarted = false
  working.value.canvas.backgroundTexture = texture
  publish()
  void regenerateCanvasBackground()
}

function updateCanvasTextureSetting(
  key: 'backgroundTextureIntensity' | 'backgroundTextureScale',
  value: string,
) {
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return
  if (!textureBurstStarted) {
    checkpoint()
    textureBurstStarted = true
  }
  working.value.canvas[key] = key === 'backgroundTextureIntensity'
    ? Math.max(0, Math.min(0.45, parsed))
    : Math.max(0.5, Math.min(4, parsed))
  publish()
  if (textureTimer !== null) window.clearTimeout(textureTimer)
  textureTimer = window.setTimeout(() => {
    textureTimer = null
    textureBurstStarted = false
    void regenerateCanvasBackground()
  }, 220)
}

function finishCanvasTextureSetting() {
  if (textureTimer !== null) {
    window.clearTimeout(textureTimer)
    textureTimer = null
  }
  textureBurstStarted = false
  void regenerateCanvasBackground()
}

async function uploadCanvasBackground(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const asset = await uploadEditorAsset(file)
    checkpoint()
    working.value.canvas.backgroundImage = asset.url
    working.value.canvas.backgroundTexture = 'none'
    publish()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '背景上传失败'
  }
}

function clearCanvasBackgroundImage() {
  if (!working.value.canvas.backgroundImage) return
  checkpoint()
  delete working.value.canvas.backgroundImage
  publish()
}

function addElement(type: 'text' | 'shape') {
  const highestZ = Math.max(
    0,
    ...working.value.elements.map((element) => Number(element.zIndex || 0)),
  )
  const id = `element-${type}-${Date.now()}`
  const element: PosterElement = type === 'text'
    ? {
        id,
        type: 'text',
        role: 'subtitle',
        content: '新文字',
        sourceContent: '新文字',
        autoReflow: true,
        x: Math.round(working.value.canvas.width * 0.25),
        y: Math.round(working.value.canvas.height * 0.25),
        width: Math.round(working.value.canvas.width * 0.4),
        height: Math.round(working.value.canvas.height * 0.08),
        rotation: 0,
        zIndex: highestZ + 1,
        opacity: 1,
        fontSize: 48,
        preferredFontSize: 48,
        fontWeight: 400,
        fontFamily: 'sans',
        color: '#222222',
        textAlign: 'center',
        writingMode: 'horizontal',
      }
    : {
        id,
        type: 'shape',
        role: 'colorBlock',
        shape: 'rect',
        fill: '#c9b8a4',
        x: Math.round(working.value.canvas.width * 0.25),
        y: Math.round(working.value.canvas.height * 0.25),
        width: Math.round(working.value.canvas.width * 0.3),
        height: Math.round(working.value.canvas.height * 0.16),
        rotation: 0,
        zIndex: highestZ + 1,
        opacity: 0.8,
      }
  checkpoint()
  working.value.elements.push(element)
  selectedId.value = id
  publish()
}

function addImageElement(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void insertImage(file)
}

let disposed = false
async function insertImage(file: File) {
  const target = working.value
  error.value = ''
  try {
    const asset = await uploadEditorAsset(file)
    if (disposed || working.value !== target) return
    const maxWidth = working.value.canvas.width * 0.32
    const maxHeight = working.value.canvas.height * 0.32
    const fit = Math.min(
      maxWidth / Math.max(1, asset.width),
      maxHeight / Math.max(1, asset.height),
    )
    const width = Math.max(20, Math.round(asset.width * fit))
    const height = Math.max(20, Math.round(asset.height * fit))
    const highestZ = Math.max(
      0,
      ...working.value.elements.map((element) => Number(element.zIndex || 0)),
    )
    const element: PosterElement = {
      id: `element-image-${Date.now()}`,
      type: 'image',
      role: 'decoration',
      src: asset.url,
      x: Math.round((working.value.canvas.width - width) / 2),
      y: Math.round((working.value.canvas.height - height) / 2),
      width,
      height,
      rotation: 0,
      zIndex: highestZ + 1,
      opacity: 1,
    }
    checkpoint()
    working.value.elements.push(element)
    selectedId.value = element.id
    publish()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '图片上传失败'
  }
}

function removeLayer(id: string) {
  if (!working.value.elements.some((item) => item.id === id)) return
  const target = working.value.elements.find((item) => item.id === id)
  if (!target || !window.confirm(`确定删除「${layerLabel(target)}」图层吗？`)) return
  checkpoint()
  working.value.elements = working.value.elements.filter((item) => item.id !== id)
  if (selectedId.value === id) {
    selectedId.value = [...working.value.elements]
      .sort((a, b) => b.zIndex - a.zIndex)[0]?.id ?? null
  }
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

function moveLayer(id: string, offset: -1 | 1) {
  const layers = [...orderedLayers.value]
  const sourceIndex = layers.findIndex((item) => item.id === id)
  const targetIndex = sourceIndex + offset
  if (sourceIndex < 0 || targetIndex < 0 || targetIndex >= layers.length) return
  checkpoint()
  const [moved] = layers.splice(sourceIndex, 1)
  layers.splice(targetIndex, 0, moved)
  layers.forEach((item, index) => {
    item.zIndex = layers.length - index
  })
  selectedId.value = id
  publish()
}

function finishLayerDrag() {
  draggingLayerId.value = null
  dragOverLayerId.value = null
}

function acceptsClipboard(event: ClipboardEvent) {
  return !event.defaultPrevented && !(event.target instanceof HTMLElement &&
    event.target.closest('input, textarea, select, [contenteditable], [role="dialog"]'))
}

const layerMime = 'application/x-smartmerch-layer'
function onCopy(event: ClipboardEvent) {
  if (!selected.value || !event.clipboardData || !acceptsClipboard(event) ||
      window.getSelection()?.toString()) return
  copyLayer(selected.value)
  event.clipboardData.setData(layerMime, 'layer')
  event.clipboardData.setData('text/plain', layerLabel(selected.value))
  event.preventDefault()
}

function onPaste(event: ClipboardEvent) {
  const data = event.clipboardData
  if (!data || !acceptsClipboard(event)) return
  const file = Array.from(data.items).find(item => item.type.startsWith('image/'))?.getAsFile()
  if (file) {
    event.preventDefault()
    void insertImage(file)
    return
  }
  if (!data.getData(layerMime)) return
  const pasted = pasteLayer<PosterElement>('element')
  if (!pasted) return
  event.preventDefault()
  checkpoint()
  working.value.elements.push(pasted)
  selectedId.value = pasted.id
  publish()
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
  const key = event.key.toLowerCase()
  if (key === 'z') {
    event.preventDefault()
    if (event.shiftKey) redo()
    else undo()
  } else if (key === 'y') {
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
  window.addEventListener('copy', onCopy)
  window.addEventListener('paste', onPaste)
  void document.fonts?.ready.then(() => {
    // Measuring fonts is not a user edit. Publish only on a real change.
    if (!disposed) normalizeTextElements(working.value.elements)
  })
})
onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('copy', onCopy)
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('keydown', onKeydown)
  if (textureTimer !== null) window.clearTimeout(textureTimer)
  if (backgroundColorTimer !== null) window.clearTimeout(backgroundColorTimer)
  textureRequest += 1
})
</script>

<template>
  <div class="grid w-full gap-5 xl:h-full xl:min-h-0 xl:grid-cols-[minmax(0,1fr)_280px] xl:grid-rows-[minmax(0,1fr)]">
    <div class="min-w-0 xl:flex xl:h-full xl:min-h-0 xl:flex-col">
      <div class="mb-3 flex shrink-0 items-center justify-between">
        <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">图层编辑器 · Ctrl+C / Ctrl+V 复制图层</p>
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
      <div class="flex justify-center overflow-auto bg-warm-100 p-4 xl:min-h-0 xl:flex-1 xl:items-center xl:overflow-x-auto xl:overflow-y-hidden">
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
                letterSpacing: `${(element.letterSpacing || 0) * scale}px`,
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
                  textAlign: element.lineAlignments?.[index] === 'justify'
                    ? 'left'
                    : element.lineAlignments?.[index] || element.textAlign || 'left',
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

    <aside class="border border-warm-300 bg-paper p-4 xl:min-h-0 xl:overflow-y-auto xl:overscroll-contain xl:pr-2">
      <div class="mb-4 rounded border border-warm-300 p-3">
        <p class="font-display text-sm">作品背景</p>
        <div class="mt-2 flex items-center gap-2">
          <input
            class="h-8 w-12 cursor-pointer"
            type="color"
            :value="canvasBackgroundColor"
            @input="editCanvasBackgroundColor(($event.target as HTMLInputElement).value)"
            @change="finishCanvasBackgroundColor"
          />
          <span class="font-mono text-xs text-ink-soft">{{ canvasBackgroundColor }}</span>
        </div>
        <div class="mt-3 grid grid-cols-3 gap-1.5">
          <button
            v-for="texture in BACKGROUND_TEXTURES"
            :key="texture.id"
            type="button"
            class="border px-1.5 py-2 text-[9px]"
            :class="canvasBackgroundTexture === texture.id ? 'border-ink bg-warm-100' : 'border-warm-300'"
            :title="texture.description"
            @click="setCanvasBackgroundTexture(texture.id as CanvasTexture)"
          >{{ texture.label }}</button>
        </div>
        <label class="mt-3 block text-[10px] text-ink-soft">
          纹理强度 {{ Math.round(canvasTextureIntensity * 100) }}%
          <input
            class="mt-1 w-full"
            type="range"
            min="0"
            max="0.45"
            step="0.01"
            :value="canvasTextureIntensity"
            @input="updateCanvasTextureSetting('backgroundTextureIntensity', ($event.target as HTMLInputElement).value)"
            @change="finishCanvasTextureSetting"
          />
        </label>
        <label class="mt-2 block text-[10px] text-ink-soft">
          纹理尺度 {{ canvasTextureScale.toFixed(1) }}×
          <input
            class="mt-1 w-full"
            type="range"
            min="0.5"
            max="4"
            step="0.1"
            :value="canvasTextureScale"
            @input="updateCanvasTextureSetting('backgroundTextureScale', ($event.target as HTMLInputElement).value)"
            @change="finishCanvasTextureSetting"
          />
        </label>
        <p v-if="textureBusy" class="mt-2 flex items-center gap-1.5 text-[10px] text-sage">
          <span class="dot-pulse"></span> 正在更新背景纹理…
        </p>
        <div class="mt-2 flex gap-2">
          <label class="btn-rect cursor-pointer px-2 py-1 text-[10px]">
            上传背景
            <input class="hidden" type="file" accept="image/png,image/jpeg,image/webp" @change="uploadCanvasBackground" />
          </label>
          <button
            v-if="working.canvas.backgroundImage"
            class="px-2 py-1 text-[10px] text-ink-faint hover:text-ink"
            @click="clearCanvasBackgroundImage"
          >恢复纯色</button>
        </div>
        <p v-if="canvasBackgroundTexture !== 'none'" class="mt-2 text-[10px] leading-relaxed text-ink-faint">
          纹理只重算背景，不会重新抠图或重排文字。
        </p>
      </div>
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
        <div class="mb-3 grid grid-cols-2 gap-2">
          <label class="text-xs text-ink-soft">
            元素类型
            <select class="field-input mt-1" :value="selected.type" @change="editField('type', ($event.target as HTMLSelectElement).value)">
              <option value="text">文字</option>
              <option value="image">图片</option>
              <option value="shape">形状</option>
            </select>
          </label>
          <label class="text-xs text-ink-soft">
            语义角色
            <select class="field-input mt-1" :value="normalizePosterRole(selected.role)" @change="editField('role', ($event.target as HTMLSelectElement).value)">
              <option v-for="role in POSTER_ROLE_OPTIONS" :key="role.value" :value="role.value">
                {{ role.label }}
              </option>
            </select>
          </label>
          <label class="text-xs text-ink-soft">
            层级 zIndex
            <input class="field-input mt-1" type="number" :value="selected.zIndex" @change="editField('zIndex', ($event.target as HTMLInputElement).value)" />
          </label>
          <label class="text-xs text-ink-soft">
            透明度
            <input class="field-input mt-1" type="number" min="0" max="1" step="0.05" :value="selected.opacity ?? 1" @change="editField('opacity', ($event.target as HTMLInputElement).value)" />
          </label>
        </div>
        <label class="mb-3 block text-xs text-ink-soft">
          透明度 {{ Math.round((selected.opacity ?? 1) * 100) }}%
          <input
            class="mt-2 w-full"
            type="range"
            min="0"
            max="1"
            step="0.01"
            :value="selected.opacity ?? 1"
            @input="editField('opacity', ($event.target as HTMLInputElement).value)"
          />
        </label>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          文字
          <textarea
            class="field-textarea mt-1 min-h-20"
            :value="textEditValue(selected)"
            @input="editField('content', ($event.target as HTMLTextAreaElement).value)"
            @blur="finishLiveEdit"
          ></textarea>
        </label>
        <label v-if="selected.type === 'text'" class="mb-3 block text-xs text-ink-soft">
          字号<input class="field-input mt-1" type="number" :value="selected.fontSize" @change="editField('fontSize', ($event.target as HTMLInputElement).value)" />
        </label>
        <div v-if="selected.type === 'text'" class="mb-3 grid grid-cols-2 gap-2">
          <label class="text-xs text-ink-soft">
            字重
            <select class="field-input mt-1" :value="selected.fontWeight || 400" @change="editField('fontWeight', ($event.target as HTMLSelectElement).value)">
              <option v-for="weight in [300, 400, 500, 600, 700, 800, 900]" :key="weight" :value="weight">{{ weight }}</option>
            </select>
          </label>
          <label class="text-xs text-ink-soft">
            对齐
            <select class="field-input mt-1" :value="selected.textAlign || 'left'" @change="editField('textAlign', ($event.target as HTMLSelectElement).value)">
              <option value="left">左</option>
              <option value="center">中</option>
              <option value="right">右</option>
            </select>
          </label>
          <label class="text-xs text-ink-soft">
            行高
            <input class="field-input mt-1" type="number" min="0" :value="selected.lineHeight || selected.fontSize || 40" @change="editField('lineHeight', ($event.target as HTMLInputElement).value)" />
          </label>
          <label class="text-xs text-ink-soft">
            字间距
            <input class="field-input mt-1" type="number" step="0.5" :value="selected.letterSpacing || 0" @change="editField('letterSpacing', ($event.target as HTMLInputElement).value)" />
          </label>
          <label class="text-xs text-ink-soft">
            垂直对齐
            <select class="field-input mt-1" :value="selected.verticalAlign || 'top'" @change="editField('verticalAlign', ($event.target as HTMLSelectElement).value)">
              <option value="top">顶部</option>
              <option value="middle">居中</option>
              <option value="bottom">底部</option>
            </select>
          </label>
        </div>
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
          颜色<input
            class="mt-1 h-9 w-full"
            type="color"
            :value="selected.color?.slice(0, 7) || '#222222'"
            @input="editField('color', ($event.target as HTMLInputElement).value)"
            @change="finishLiveEdit"
          />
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
        <div v-if="selected.type === 'image'" class="mb-3 grid grid-cols-3 gap-2">
          <label class="text-xs text-ink-soft">
            模糊
            <input class="field-input mt-1" type="number" min="0" :value="selected.blur || 0" @change="editField('blur', ($event.target as HTMLInputElement).value)" />
          </label>
          <label class="flex items-center gap-2 pt-5 text-xs text-ink-soft">
            <input type="checkbox" :checked="!!selected.flipX" @change="editField('flipX', String(($event.target as HTMLInputElement).checked))" />
            水平翻转
          </label>
          <label class="flex items-center gap-2 pt-5 text-xs text-ink-soft">
            <input type="checkbox" :checked="!!selected.flipY" @change="editField('flipY', String(($event.target as HTMLInputElement).checked))" />
            垂直翻转
          </label>
        </div>
        <label v-if="selected.type === 'shape'" class="mb-3 block text-xs text-ink-soft">
          色块颜色
          <input
            class="mt-1 h-9 w-full"
            type="color"
            :value="selected.fill?.slice(0, 7) || '#ffffff'"
            @input="editField('fill', ($event.target as HTMLInputElement).value)"
            @change="finishLiveEdit"
          />
        </label>
        <div v-if="selected.type === 'shape'" class="mb-3 grid grid-cols-2 gap-2">
          <label class="text-xs text-ink-soft">
            圆角
            <input class="field-input mt-1" type="number" min="0" :value="selected.radius || 0" @change="editField('radius', ($event.target as HTMLInputElement).value)" />
          </label>
          <label class="text-xs text-ink-soft">
            模糊
            <input class="field-input mt-1" type="number" min="0" :value="selected.blur || 0" @change="editField('blur', ($event.target as HTMLInputElement).value)" />
          </label>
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
          <div class="mb-2 grid grid-cols-3 gap-2">
            <button class="btn-rect justify-center px-2 py-1 text-[11px]" @click="addElement('text')">+ 文字</button>
            <label class="btn-rect justify-center px-2 py-1 text-center text-[11px]">
              + 图片
              <input class="hidden" type="file" accept="image/png,image/jpeg,image/webp" @change="addImageElement" />
            </label>
            <button class="btn-rect justify-center px-2 py-1 text-[11px]" @click="addElement('shape')">+ 色块</button>
          </div>
          <p class="pb-1 text-[10px] text-ink-faint">拖动调整顺序；点击右侧 × 删除，Ctrl+Z 可撤销</p>
          <div
            v-for="(element, index) in orderedLayers"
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
              class="h-6 w-6 border border-warm-300 text-[11px] disabled:opacity-25"
              :disabled="index === 0"
              title="上移一层"
              @pointerdown.stop
              @click.stop="moveLayer(element.id, -1)"
            >↑</button>
            <button
              type="button"
              draggable="false"
              class="h-6 w-6 border border-warm-300 text-[11px] disabled:opacity-25"
              :disabled="index === orderedLayers.length - 1"
              title="下移一层"
              @pointerdown.stop
              @click.stop="moveLayer(element.id, 1)"
            >↓</button>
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
