<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import {
  assetUrl,
  deletePosterTemplate,
  fetchPosterTemplate,
  updatePosterTemplate,
  uploadEditorAsset,
  type PosterTemplate,
} from '@/services/posterApi'
import { FONT_GROUPS, fontStack } from '@/data/fonts'
import {
  POSTER_ROLE_OPTIONS,
  normalizePosterRole,
  posterRoleLabel,
} from '@/data/posterRoles'
import {
  BACKGROUND_TEXTURES,
  backgroundTextureStyle,
} from '@/utils/backgroundTexture'
import { referenceProductColor } from '@/utils/color'
import { copyLayer, pasteLayer } from '@/utils/layerClipboard'
import { resizeRotatedBox, type ResizeDirection } from '@/utils/layerGeometry'
import ImageCropDialog from '@/components/studio/ImageCropDialog.vue'

type Guide = { axis: 'x' | 'y'; position: number }

const route = useRoute()
const router = useRouter()
const templateId = String(route.params.templateId ?? '')
let savedSnapshot = ''

const template = ref<PosterTemplate | null>(null)
const readOnly = computed(() => Boolean(template.value?.builtin))
const selectedLayerId = ref('')
const loading = ref(true)
const saving = ref(false)
const deleting = ref(false)
const error = ref('')
const message = ref('')
const showAdvanced = ref(false)
const posterRef = ref<HTMLElement | null>(null)
const guides = ref<Guide[]>([])
const draggingLayerId = ref('')
const dragOverLayerId = ref('')
const history = ref<PosterTemplate[]>([])
const future = ref<PosterTemplate[]>([])
const layersOpen = ref(false)
const cropOpen = ref(false)
const SNAP_THRESHOLD_PX = 8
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

const layers = computed<any[]>(() => (template.value?.layers ?? []) as any[])
const fields = computed<any[]>(() => (template.value?.fields ?? []) as any[])
const decorations = computed<any[]>(() => (template.value?.decorations ?? []) as any[])
const orderedLayers = computed(() => (
  [...layers.value].sort((a, b) => Number(b.zIndex || 0) - Number(a.zIndex || 0))
))
const selectedLayer = computed<any | null>(
  () => layers.value.find((item) => item.id === selectedLayerId.value) ?? null,
)
const overlappingLayers = computed(() => {
  if (!selectedLayer.value) return []
  const active = rotatedBounds(selectedLayer.value)
  return layers.value
    .filter((layer) => (
      layer.id !== selectedLayer.value?.id
      && overlapsBounds(active, rotatedBounds(layer))
    ))
    .sort((a, b) => Number(b.zIndex || 0) - Number(a.zIndex || 0))
})
const scale = computed(() => {
  const canvas = template.value?.canvas
  if (!canvas) return 0.3
  return Math.min(0.38, 500 / canvas.width, 560 / canvas.height)
})
const previewWidth = computed(() => Number(template.value?.canvas.width ?? 1080) * scale.value)
const previewHeight = computed(() => Number(template.value?.canvas.height ?? 1440) * scale.value)
const backgroundColor = computed({
  get: () => String((template.value?.background as any)?.color || '#f5f5f5'),
  set: (value: string) => {
    if (!template.value) return
    checkpoint()
    template.value.background = { ...(template.value.background as any), color: value }
  },
})
const backgroundTexture = computed({
  get: () => String((template.value?.background as any)?.texture || 'none'),
  set: (value: string) => {
    if (!template.value) return
    checkpoint()
    template.value.background = { ...(template.value.background as any), texture: value }
  },
})
const textureIntensity = computed({
  get: () => Number((template.value?.background as any)?.textureIntensity ?? 0.12),
  set: (value: number) => {
    if (!template.value) return
    checkpoint()
    template.value.background = {
      ...(template.value.background as any),
      textureIntensity: Math.max(0, Math.min(0.45, Number(value) || 0)),
    }
  },
})
const textureScale = computed({
  get: () => Number((template.value?.background as any)?.textureScale ?? 1),
  set: (value: number) => {
    if (!template.value) return
    checkpoint()
    template.value.background = {
      ...(template.value.background as any),
      textureScale: Math.max(0.5, Math.min(4, Number(value) || 1)),
    }
  },
})
const previewBackgroundStyle = computed(() => backgroundTextureStyle(
  backgroundColor.value,
  backgroundTexture.value,
  textureIntensity.value,
  textureScale.value,
))
const productReferenceColor = computed(() => referenceProductColor(
  template.value?.style,
  backgroundColor.value,
))
const adjectives = computed({
  get: () => ((template.value?.style as any)?.adjectives ?? []).join('、'),
  set: (value: string) => {
    if (!template.value) return
    checkpoint()
    template.value.style = {
      ...(template.value.style as any),
      adjectives: value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean).slice(0, 5),
    }
  },
})
const palette = computed({
  get: () => ((template.value?.style as any)?.palette ?? []).join(', '),
  set: (value: string) => {
    if (!template.value) return
    checkpoint()
    template.value.style = {
      ...(template.value.style as any),
      palette: value.split(/[,\s]+/).map((item) => item.trim()).filter(Boolean),
    }
  },
})

function checkpoint() {
  if (!template.value) return
  history.value.push(JSON.parse(JSON.stringify(template.value)) as PosterTemplate)
  if (history.value.length > 40) history.value.shift()
  future.value = []
}

function restoreSnapshot(snapshot: PosterTemplate) {
  template.value = JSON.parse(JSON.stringify(snapshot)) as PosterTemplate
  if (!template.value.layers.some(
    (layer) => String(layer.id) === selectedLayerId.value,
  )) {
    selectedLayerId.value = String(orderedLayers.value[0]?.id ?? '')
  }
}

function undo() {
  const previous = history.value.pop()
  if (!previous || !template.value) return
  future.value.push(JSON.parse(JSON.stringify(template.value)) as PosterTemplate)
  restoreSnapshot(previous)
}

function redo() {
  const next = future.value.pop()
  if (!next || !template.value) return
  history.value.push(JSON.parse(JSON.stringify(template.value)) as PosterTemplate)
  restoreSnapshot(next)
}

function layerBbox(layer: any): number[] {
  const value = layer?.bbox
  return Array.isArray(value) && value.length === 4 ? value.map(Number) : [0, 0, 0.2, 0.1]
}

function layerImageSrc(layer: any) {
  return String(layer?.assetId || layer?.src || '')
}

function imageCropStyle(layer: any) {
  const crop = layer.crop ?? { x: 0, y: 0, width: 1, height: 1 }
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
  if (!selectedLayer.value) return
  checkpoint()
  selectedLayer.value.crop = crop
  cropOpen.value = false
}

function restoreFullImage() {
  if (!selectedLayer.value) return
  checkpoint()
  delete selectedLayer.value.crop
}

async function uploadLayerImage(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !selectedLayer.value || selectedLayer.value.type !== 'image') return
  error.value = ''
  try {
    const asset = await uploadEditorAsset(file)
    checkpoint()
    selectedLayer.value.assetId = asset.url
    delete selectedLayer.value.src
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '图片上传失败'
  }
}

function layerStyle(layer: any): any {
  if (!layer.style || typeof layer.style !== 'object') layer.style = {}
  return layer.style
}

function layerBoxStyle(layer: any) {
  const bbox = layerBbox(layer)
  return {
    left: `${bbox[0] * previewWidth.value}px`,
    top: `${bbox[1] * previewHeight.value}px`,
    width: `${Math.max(2, bbox[2] * previewWidth.value)}px`,
    height: `${Math.max(2, bbox[3] * previewHeight.value)}px`,
    zIndex: Number(layer.zIndex || 0),
    opacity: Number(layer.opacity ?? 1),
    transform: `rotate(${Number(layer.rotation || 0)}deg)`,
  }
}

function guideStyle(guide: Guide) {
  if (guide.axis === 'x') {
    return {
      left: `${guide.position * previewWidth.value}px`,
      top: '0',
      width: '1px',
      height: `${previewHeight.value}px`,
    }
  }
  return {
    left: '0',
    top: `${guide.position * previewHeight.value}px`,
    width: `${previewWidth.value}px`,
    height: '1px',
  }
}

function selectionBoxStyle(layer: any) {
  const bbox = layerBbox(layer)
  return {
    left: `${bbox[0] * previewWidth.value}px`,
    top: `${bbox[1] * previewHeight.value}px`,
    width: `${Math.max(2, bbox[2] * previewWidth.value)}px`,
    height: `${Math.max(2, bbox[3] * previewHeight.value)}px`,
    zIndex: 100000,
    transform: `rotate(${Number(layer.rotation || 0)}deg)`,
  }
}

function setLayer(layer: any, key: string, value: unknown) {
  if (layer[key] === value) return
  checkpoint()
  layer[key] = value
}

function setDefaultText(layer: any, value: string) {
  if (layer.defaultText === value && layer.defaultTextEdited) return
  checkpoint()
  layer.defaultText = value
  layer.defaultTextEdited = true
}

function setLayerStyle(layer: any, key: string, value: unknown) {
  if (layerStyle(layer)[key] === value) return
  checkpoint()
  layerStyle(layer)[key] = value
}

function setLayerFont(layer: any, fontId: string) {
  checkpoint()
  layerStyle(layer).fontId = fontId
  layerStyle(layer).fontSelection = 'manual'
}

function setBbox(layer: any, index: number, value: string) {
  checkpoint()
  const bbox = [...layerBbox(layer)]
  bbox[index] = Number(value)
  layer.bbox = bbox
  inferWritingMode(layer)
}

function inferWritingMode(layer: any) {
  if (layer.type !== 'text') return
  if (
    layerStyle(layer).writingModeSource === 'manual'
    || layerStyle(layer).writingModeSource === 'vision'
  ) return
  if (
    layerStyle(layer).writingMode === 'horizontal'
    || layerStyle(layer).writingMode === 'vertical'
  ) {
    layerStyle(layer).writingModeSource = 'vision'
    return
  }
  const bbox = layerBbox(layer)
  layerStyle(layer).writingModeSource = 'inferred'
  layerStyle(layer).writingMode = bbox[3] > bbox[2] * 1.6 ? 'vertical' : 'horizontal'
}

function setWritingMode(layer: any, value: string) {
  checkpoint()
  layerStyle(layer).writingMode = value
  layerStyle(layer).writingModeSource = 'manual'
}

function setLayerRole(layer: any, value: string) {
  checkpoint()
  const role = normalizePosterRole(value)
  layer.role = role
  if (role === 'colorBlock') {
    const fill = String(
      layerStyle(layer).fill
      || layer.fill
      || productReferenceColor.value
      || '#ffffff'
    )
    layer.type = 'shape'
    layer.shape = 'rect'
    layer.fill = fill
    layerStyle(layer).fill = fill
    layerStyle(layer).shape = 'rect'
  }
  if (role === 'logo' && layer.type === 'image' && !layer.assetId) {
    const bbox = layerBbox(layer)
    const size = Math.max(12, Math.round(bbox[3] * Number(template.value?.canvas.height || 1440) * 0.55))
    layer.type = 'text'
    layer.bindTo = 'logo'
    layer.defaultText = ''
    layerStyle(layer).fontId ||= 'sans'
    layerStyle(layer).fontSize ||= size
    layerStyle(layer).referenceFontSize ||= size
    layerStyle(layer).preserveReferenceFontSize = true
    layerStyle(layer).fontWeight ||= 700
    layerStyle(layer).color ||= '#222222'
    layerStyle(layer).textAlign ||= 'center'
    if (!fields.value.some((field) => field.key === 'logo')) {
      fields.value.push({
        key: 'logo',
        label: '品牌/Logo',
        type: 'text',
        required: true,
        maxChars: 24,
        maxLines: 1,
        replaceable: true,
      })
    }
  }
}

function selectLayer(layer: any) {
  selectedLayerId.value = String(layer.id)
}

function addLayer(type: 'text' | 'image' | 'shape') {
  if (!template.value) return
  checkpoint()
  const highestZ = Math.max(0, ...layers.value.map(
    (layer) => Number(layer.zIndex || 0),
  ))
  const suffix = `${Date.now()}-${layers.value.length + 1}`
  const id = `layer-${type}-${suffix}`
  let layer: any
  if (type === 'text') {
    let fieldKey = `text_${suffix}`
    while (fields.value.some((field) => field.key === fieldKey)) {
      fieldKey = `${fieldKey}_1`
    }
    template.value.fields.push({
      key: fieldKey,
      label: '新文字',
      type: 'text',
      required: false,
      maxChars: 60,
      maxLines: 3,
      replaceable: true,
    })
    layer = {
      id,
      type: 'text',
      role: 'subtitle',
      bbox: [0.2, 0.2, 0.4, 0.08],
      rotation: 0,
      zIndex: highestZ + 1,
      opacity: 1,
      bindTo: fieldKey,
      defaultText: '新文字',
      defaultTextEdited: true,
      style: {
        fontId: 'sans',
        fontSize: 48,
        referenceFontSize: 48,
        fontSizeSource: 'template',
        fontWeight: 400,
        color: '#222222',
        textAlign: 'center',
        writingMode: 'horizontal',
      },
    }
  } else if (type === 'image') {
    layer = {
      id,
      type: 'image',
      role: 'decoration',
      bbox: [0.2, 0.2, 0.25, 0.25],
      rotation: 0,
      zIndex: highestZ + 1,
      opacity: 1,
      assetId: null,
      bindTo: null,
      slot: 'decoration',
      description: '画面中央的装饰物',
      importance: 'secondary',
    }
  } else {
    layer = {
      id,
      type: 'shape',
      role: 'colorBlock',
      bbox: [0.2, 0.2, 0.3, 0.18],
      rotation: 0,
      zIndex: highestZ + 1,
      opacity: 1,
      shape: 'rect',
      fill: productReferenceColor.value,
      style: {
        shape: 'rect',
        fill: productReferenceColor.value,
      },
    }
  }
  template.value.layers.push(layer)
  selectedLayerId.value = id
}

function applyLayerOrder(nextLayers: any[]) {
  if (!template.value) return
  const highest = nextLayers.length
  nextLayers.forEach((layer, index) => {
    layer.zIndex = highest - index
  })
  template.value.layers = nextLayers
}

function moveLayer(layerId: string, offset: -1 | 1) {
  const nextLayers = [...orderedLayers.value]
  const sourceIndex = nextLayers.findIndex((layer) => String(layer.id) === layerId)
  const targetIndex = sourceIndex + offset
  if (sourceIndex < 0 || targetIndex < 0 || targetIndex >= nextLayers.length) return
  checkpoint()
  const [moved] = nextLayers.splice(sourceIndex, 1)
  nextLayers.splice(targetIndex, 0, moved)
  applyLayerOrder(nextLayers)
  selectedLayerId.value = layerId
}

function startLayerDrag(event: DragEvent, layer: any) {
  draggingLayerId.value = String(layer.id)
  selectedLayerId.value = draggingLayerId.value
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', draggingLayerId.value)
  }
}

function dropLayer(event: DragEvent, targetId: string) {
  event.preventDefault()
  const sourceId = draggingLayerId.value
  draggingLayerId.value = ''
  dragOverLayerId.value = ''
  if (!sourceId || sourceId === targetId) return
  const nextLayers = [...orderedLayers.value]
  const sourceIndex = nextLayers.findIndex((layer) => String(layer.id) === sourceId)
  const targetIndex = nextLayers.findIndex((layer) => String(layer.id) === targetId)
  if (sourceIndex < 0 || targetIndex < 0) return
  checkpoint()
  const [moved] = nextLayers.splice(sourceIndex, 1)
  nextLayers.splice(targetIndex, 0, moved)
  applyLayerOrder(nextLayers)
  selectedLayerId.value = sourceId
}

function deleteLayer(layerId: string) {
  if (!template.value) return
  const layer = layers.value.find((item) => String(item.id) === layerId)
  if (!layer) return
  const label = posterRoleLabel(layer.role) || layer.id
  if (!window.confirm(`确定删除「${label}」图层吗？保存模板后生效。`)) return
  checkpoint()
  const boundField = String(layer.bindTo || '')
  template.value.layers = template.value.layers.filter(
    (item) => String(item.id) !== layerId,
  )
  if (
    layer.type === 'text'
    && boundField
    && !template.value.layers.some((item) => String(item.bindTo || '') === boundField)
  ) {
    template.value.fields = template.value.fields.filter(
      (field) => String(field.key) !== boundField,
    )
  }
  if (selectedLayerId.value === layerId) {
    selectedLayerId.value = String(orderedLayers.value[0]?.id ?? '')
  }
}

function rotatedBounds(layer: any) {
  const bbox = layerBbox(layer)
  const angle = Number(layer.rotation || 0) * Math.PI / 180
  const cosine = Math.abs(Math.cos(angle))
  const sine = Math.abs(Math.sin(angle))
  const canvasWidth = Number(template.value?.canvas.width || 1)
  const canvasHeight = Number(template.value?.canvas.height || 1)
  const halfWidth = (
    bbox[2] * canvasWidth * cosine
    + bbox[3] * canvasHeight * sine
  ) / 2 / canvasWidth
  const halfHeight = (
    bbox[2] * canvasWidth * sine
    + bbox[3] * canvasHeight * cosine
  ) / 2 / canvasHeight
  const centerX = bbox[0] + bbox[2] / 2
  const centerY = bbox[1] + bbox[3] / 2
  return {
    left: centerX - halfWidth,
    right: centerX + halfWidth,
    top: centerY - halfHeight,
    bottom: centerY + halfHeight,
  }
}

function overlapsBounds(
  first: { left: number; right: number; top: number; bottom: number },
  second: { left: number; right: number; top: number; bottom: number },
) {
  return (
    Math.min(first.right, second.right) - Math.max(first.left, second.left) > 0.001
    && Math.min(first.bottom, second.bottom) - Math.max(first.top, second.top) > 0.001
  )
}

function snapDrag(
  origin: number[],
  deltaX: number,
  deltaY: number,
  ignoredId: string,
  rotation: number,
) {
  const bbox = [
    origin[0] + deltaX,
    origin[1] + deltaY,
    origin[2],
    origin[3],
  ]
  const active = rotatedBounds({ bbox, rotation })
  const targetsX = [0, 0.5, 1]
  const targetsY = [0, 0.5, 1]
  for (const layer of layers.value) {
    if (layer.id === ignoredId) continue
    const bounds = rotatedBounds(layer)
    targetsX.push(bounds.left, (bounds.left + bounds.right) / 2, bounds.right)
    targetsY.push(bounds.top, (bounds.top + bounds.bottom) / 2, bounds.bottom)
  }

  const findSnap = (anchors: number[], targets: number[], threshold: number) => {
    let bestDelta = threshold + 1
    let position: number | null = null
    for (const target of targets) {
      for (const anchor of anchors) {
        const delta = target - anchor
        if (Math.abs(delta) < Math.abs(bestDelta)) {
          bestDelta = delta
          position = target
        }
      }
    }
    return Math.abs(bestDelta) <= threshold
      ? { delta: bestDelta, position }
      : { delta: 0, position: null }
  }

  const xSnap = findSnap(
    [active.left, (active.left + active.right) / 2, active.right],
    targetsX,
    SNAP_THRESHOLD_PX / Math.max(1, previewWidth.value),
  )
  const ySnap = findSnap(
    [active.top, (active.top + active.bottom) / 2, active.bottom],
    targetsY,
    SNAP_THRESHOLD_PX / Math.max(1, previewHeight.value),
  )
  return {
    deltaX: deltaX + xSnap.delta,
    deltaY: deltaY + ySnap.delta,
    guides: [
      ...(xSnap.position === null ? [] : [{ axis: 'x' as const, position: xSnap.position }]),
      ...(ySnap.position === null ? [] : [{ axis: 'y' as const, position: ySnap.position }]),
    ],
  }
}

function pointInsideLayer(event: PointerEvent, layer: any) {
  if (!posterRef.value) return false
  const bounds = posterRef.value.getBoundingClientRect()
  const bbox = layerBbox(layer)
  const canvasWidth = Number(template.value?.canvas.width || 1)
  const canvasHeight = Number(template.value?.canvas.height || 1)
  const x = (
    (event.clientX - bounds.left) / bounds.width
    - (bbox[0] + bbox[2] / 2)
  ) * canvasWidth
  const y = (
    (event.clientY - bounds.top) / bounds.height
    - (bbox[1] + bbox[3] / 2)
  ) * canvasHeight
  const angle = -Number(layer.rotation || 0) * Math.PI / 180
  const localX = x * Math.cos(angle) - y * Math.sin(angle)
  const localY = x * Math.sin(angle) + y * Math.cos(angle)
  return (
    Math.abs(localX) <= bbox[2] * canvasWidth / 2
    && Math.abs(localY) <= bbox[3] * canvasHeight / 2
  )
}

function beginLayerInteraction(event: PointerEvent, hitLayer: any) {
  if (event.button !== 0) return
  const active = selectedLayer.value
  if (
    active
    && active.id !== hitLayer.id
    && pointInsideLayer(event, active)
  ) {
    startMove(event, active)
    return
  }
  startMove(event, hitLayer)
}

function startMove(event: PointerEvent, layer: any) {
  if (event.button !== 0 || !posterRef.value) return
  event.preventDefault()
  event.stopPropagation()
  selectLayer(layer)
  const bounds = posterRef.value.getBoundingClientRect()
  const startX = event.clientX
  const startY = event.clientY
  const origin = layerBbox(layer)
  let changed = false
  const move = (next: PointerEvent) => {
    const rawDeltaX = (next.clientX - startX) / bounds.width
    const rawDeltaY = (next.clientY - startY) / bounds.height
    const snapped = snapDrag(
      origin,
      rawDeltaX,
      rawDeltaY,
      String(layer.id),
      Number(layer.rotation || 0),
    )
    const dx = snapped.deltaX
    const dy = snapped.deltaY
    const nextBbox = [
      Math.max(-origin[2] / 2, Math.min(1 - origin[2] / 2, origin[0] + dx)),
      Math.max(-origin[3] / 2, Math.min(1 - origin[3] / 2, origin[1] + dy)),
      origin[2],
      origin[3],
    ]
    if (!changed && nextBbox.some((value, index) => value !== origin[index])) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    layer.bbox = nextBbox
    guides.value = snapped.guides
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    guides.value = []
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
}

function startResize(event: PointerEvent, layer: any, direction: ResizeDirection) {
  if (!posterRef.value) return
  event.preventDefault()
  event.stopPropagation()
  selectLayer(layer)
  const bounds = posterRef.value.getBoundingClientRect()
  const startX = event.clientX
  const startY = event.clientY
  const origin = layerBbox(layer)
  const rotation = Number(layer.rotation || 0) * Math.PI / 180
  const cosine = Math.cos(rotation)
  const sine = Math.sin(rotation)
  let changed = false
  const move = (next: PointerEvent) => {
    const dx = next.clientX - startX
    const dy = next.clientY - startY
    const localX = (dx * cosine + dy * sine) / bounds.width
    const localY = (-dx * sine + dy * cosine) / bounds.height
    const nextBbox = resizeRotatedBox({
      box: origin as [number, number, number, number],
      direction,
      localDeltaX: localX,
      localDeltaY: localY,
      rotation: Number(layer.rotation || 0),
      minWidth: 0.02,
      minHeight: 0.02,
      centerBounds: { width: 1, height: 1 },
      coordinateScale: {
        x: Number(template.value?.canvas.width || 1),
        y: Number(template.value?.canvas.height || 1),
      },
    })
    if (!changed && nextBbox.some(
      (value, index) => value !== layer.bbox[index],
    )) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    layer.bbox = nextBbox
    inferWritingMode(layer)
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
}

function startRotate(event: PointerEvent, layer: any) {
  if (!posterRef.value) return
  event.preventDefault()
  event.stopPropagation()
  selectLayer(layer)
  const bounds = posterRef.value.getBoundingClientRect()
  const bbox = layerBbox(layer)
  const centerX = bounds.left + (bbox[0] + bbox[2] / 2) * bounds.width
  const centerY = bounds.top + (bbox[1] + bbox[3] / 2) * bounds.height
  const startAngle = Math.atan2(event.clientY - centerY, event.clientX - centerX) * 180 / Math.PI
  const initial = Number(layer.rotation || 0)
  let changed = false
  const move = (next: PointerEvent) => {
    const angle = Math.atan2(next.clientY - centerY, next.clientX - centerX) * 180 / Math.PI
    let rotation = initial + angle - startAngle
    if (next.shiftKey) rotation = Math.round(rotation / 15) * 15
    const nextRotation = Math.round(
      ((((rotation + 180) % 360 + 360) % 360 - 180) * 10),
    ) / 10
    if (!changed && nextRotation !== initial) {
      checkpoint()
      changed = true
    }
    if (changed) layer.rotation = nextRotation
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
}

function setField(field: any, key: string, value: unknown) {
  if (field[key] === value) return
  checkpoint()
  field[key] = value
}

function setDecoration(item: any, key: string, value: unknown) {
  if (item[key] === value) return
  checkpoint()
  item[key] = value
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    template.value = await fetchPosterTemplate(templateId)
    savedSnapshot = JSON.stringify(template.value)
    selectedLayerId.value = String(layers.value[0]?.id ?? '')
    history.value = []
    future.value = []
  } catch (err) {
    error.value = err instanceof Error ? err.message : '模板加载失败。'
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!template.value || saving.value || readOnly.value) return
  saving.value = true
  error.value = ''
  message.value = ''
  try {
    template.value = await updatePosterTemplate(templateId, template.value)
    savedSnapshot = JSON.stringify(template.value)
    message.value = '已保存'
  } catch (err) {
    error.value = err instanceof Error ? err.message : '保存失败。'
  } finally {
    saving.value = false
  }
}

async function removeTemplate() {
  if (!template.value || readOnly.value || deleting.value) return
  if (!window.confirm(`确定删除模板「${template.value.name}」吗？删除后无法恢复，已有作品不受影响。`)) return
  deleting.value = true
  error.value = ''
  message.value = ''
  try {
    await deletePosterTemplate(templateId)
    savedSnapshot = JSON.stringify(template.value)
    await router.push('/template-import')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '删除模板失败。'
  } finally {
    deleting.value = false
  }
}

function onKeydown(event: KeyboardEvent) {
  if (readOnly.value) return
  const target = event.target
  if (target instanceof HTMLElement && target.matches('input, textarea, select, [contenteditable="true"]')) return
  if ((event.key === 'Delete' || event.key === 'Backspace') && selectedLayer.value) {
    event.preventDefault()
    deleteLayer(String(selectedLayer.value.id))
    return
  }
  if (!(event.ctrlKey || event.metaKey)) return
  const key = event.key.toLowerCase()
  if (key === 'z') {
    event.preventDefault()
    if (event.shiftKey) redo()
    else undo()
    return
  }
  if (key === 'y') {
    event.preventDefault()
    redo()
    return
  }
  if (key === 'c') {
    if (!selectedLayer.value) return
    event.preventDefault()
    copyLayer(selectedLayer.value)
    return
  }
  if (key !== 'v' || !template.value) return
  const pasted = pasteLayer<any>('layer')
  if (!pasted) return
  event.preventDefault()
  checkpoint()
  template.value.layers.push(pasted)
  selectedLayerId.value = String(pasted.id)
}

function hasUnsavedChanges() {
  return Boolean(template.value) && JSON.stringify(template.value) !== savedSnapshot
}

function onBeforeUnload(event: BeforeUnloadEvent) {
  if (!hasUnsavedChanges()) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(() => {
  if (!hasUnsavedChanges()) return true
  return window.confirm('当前模板有未保存的修改，确定离开吗？')
})

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('beforeunload', onBeforeUnload)
  void load()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('beforeunload', onBeforeUnload)
})
</script>

<template>
  <div
    class="min-h-screen bg-paper text-ink"
    :class="readOnly ? '' : 'lg:flex lg:h-screen lg:min-h-0 lg:flex-col lg:overflow-hidden'"
  >
    <header class="flex shrink-0 items-center justify-between border-b border-warm-300 px-6 py-4">
      <div class="flex items-center gap-4">
        <button class="btn-rect px-3 py-1.5 text-xs" @click="router.push('/studio')">返回工作室</button>
        <div>
          <p class="font-mono text-[10px] uppercase tracking-[0.18em] text-ink-faint">Template Editor</p>
          <h1 class="font-display text-xl">{{ template?.name || '编辑模板' }}</h1>
        </div>
      </div>
      <div class="flex items-center gap-3">
        <button class="btn-rect px-3 py-1.5 text-xs disabled:opacity-35" :disabled="!history.length" @click="undo">撤销</button>
        <button class="btn-rect px-3 py-1.5 text-xs disabled:opacity-35" :disabled="!future.length" @click="redo">重做</button>
        <span v-if="readOnly" class="border border-sage/40 bg-sage/10 px-2 py-1 text-[10px] text-sage">系统内置 · 只读</span>
        <span v-if="message" class="text-xs text-sage">{{ message }}</span>
        <span v-if="error" class="max-w-md text-xs text-red-700">{{ error }}</span>
        <button
          v-if="!readOnly"
          type="button"
          class="border border-red-200 px-3 py-1.5 text-xs text-red-700 hover:border-red-500 hover:bg-red-50 disabled:opacity-40"
          :disabled="deleting || saving"
          @click="removeTemplate"
        >{{ deleting ? '删除中…' : '删除模板' }}</button>
        <button v-if="!readOnly" class="btn-cta px-4 py-2 text-xs" :disabled="saving || loading" @click="save">
          {{ saving ? '保存中…' : '保存模板' }}
        </button>
      </div>
    </header>

    <p v-if="loading" class="p-10 text-center text-sm text-ink-faint">正在加载模板…</p>

    <main
      v-else-if="template"
      class="grid gap-6 p-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(380px,0.9fr)]"
      :class="readOnly ? 'pointer-events-none opacity-75' : 'lg:min-h-0 lg:flex-1 lg:overflow-hidden'"
    >
      <section class="flex min-h-0 min-w-0 flex-col items-center gap-3 lg:h-full lg:overflow-hidden">
        <div
          ref="posterRef"
          class="relative overflow-hidden border border-warm-300 shadow-sm"
          :style="{
            width: `${previewWidth}px`,
            height: `${previewHeight}px`,
            ...previewBackgroundStyle,
          }"
          @pointerdown.self="selectedLayerId = ''"
        >
          <div
            v-for="layer in orderedLayers"
            :key="layer.id"
            class="absolute cursor-pointer"
            :style="layerBoxStyle(layer)"
            @pointerdown="beginLayerInteraction($event, layer)"
          >
            <div
              v-if="layer.type === 'text'"
              class="h-full w-full overflow-hidden whitespace-pre-line"
              :style="{
                fontSize: `${Number(layerStyle(layer).fontSize || 40) * scale}px`,
                fontWeight: Number(layerStyle(layer).fontWeight || 400),
                fontFamily: fontStack(String(layerStyle(layer).fontId || 'sans')),
                color: String(layerStyle(layer).color || '#222222'),
                textAlign: String(layerStyle(layer).textAlign || 'left') as 'left' | 'center' | 'right',
                writingMode: (layerStyle(layer).writingMode === 'vertical' ? 'vertical-rl' : 'horizontal-tb') as 'vertical-rl' | 'horizontal-tb',
                textOrientation: 'upright',
                lineHeight: 1.12,
              }"
            >
              {{ layer.defaultText || layer.bindTo || layer.role || '文字' }}
            </div>
            <div
              v-else-if="layer.type === 'image' && layerImageSrc(layer)"
              class="relative h-full w-full overflow-hidden"
            >
              <img
                :src="assetUrl(layerImageSrc(layer))"
                alt=""
                class="absolute max-w-none"
                :style="{
                  ...imageCropStyle(layer),
                  transform: `${layer.flipX ? 'scaleX(-1)' : ''} ${layer.flipY ? 'scaleY(-1)' : ''}`.trim() || undefined,
                  filter: layer.blur ? `blur(${Number(layer.blur) * scale}px)` : undefined,
                }"
              />
            </div>
            <div
              v-else-if="layer.type === 'image'"
              class="flex h-full w-full items-center justify-center border border-dashed border-ink/30 bg-white/20 text-[10px] text-ink-faint"
            >
              {{ layer.role || '图片' }}
            </div>
            <div
              v-else
              class="h-full w-full border border-dashed border-sage/50"
              :style="{
                background: String(layerStyle(layer).fill || layer.fill || '#ffffff'),
                borderRadius: `${Number(layerStyle(layer).radius || layer.radius || 0) * scale}px`,
              }"
            ></div>
          </div>
          <div
            v-if="selectedLayer"
            class="pointer-events-none absolute outline outline-2 outline-sage"
            :style="selectionBoxStyle(selectedLayer)"
          >
            <button
              v-for="handle in RESIZE_HANDLES"
              :key="handle.direction"
              type="button"
              class="pointer-events-auto absolute h-3.5 w-3.5 rounded-full border-2 border-sage bg-white shadow"
              :class="handle.className"
              @pointerdown.stop="startResize($event, selectedLayer, handle.direction)"
            ></button>
            <button
              type="button"
              class="pointer-events-auto absolute left-1/2 top-0 flex h-4 w-4 -translate-x-1/2 -translate-y-[calc(100%+1.25rem)] items-center justify-center rounded-full border-2 border-sage bg-white text-[10px] text-sage shadow"
              @pointerdown.stop="startRotate($event, selectedLayer)"
            >↻</button>
          </div>
          <div
            v-for="(guide, index) in guides"
            :key="`${guide.axis}-${index}`"
            class="pointer-events-none absolute z-[99999] bg-sage/90"
            :style="guideStyle(guide)"
          ></div>
        </div>
        <p class="text-xs text-ink-faint">拖动时显示对齐辅助线；八个控制点伸缩；↻ 旋转；Ctrl+C / Ctrl+V 复制图层</p>
      </section>

      <aside
        class="space-y-5"
        :class="readOnly ? '' : 'lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain lg:pr-1'"
      >
        <section v-if="selectedLayer" class="border border-warm-300 bg-white/40 p-4">
          <div class="flex items-center justify-between">
            <h2 class="font-display text-lg">重叠组分</h2>
            <span class="font-mono text-[10px] text-ink-faint">{{ overlappingLayers.length }}</span>
          </div>
          <p v-if="!overlappingLayers.length" class="mt-2 text-xs text-ink-faint">
            当前图层没有重叠的其它组分
          </p>
          <div v-else class="mt-3 space-y-1">
            <button
              v-for="layer in overlappingLayers"
              :key="layer.id"
              type="button"
              class="flex w-full items-center gap-2 border border-warm-300 px-2 py-1.5 text-left text-xs hover:border-ink"
              @click="selectedLayerId = String(layer.id)"
            >
              <span class="min-w-0 flex-1 truncate">{{ posterRoleLabel(layer.role) || layer.id }}</span>
              <span class="font-mono text-[9px] text-ink-faint">z{{ layer.zIndex }}</span>
            </button>
          </div>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">基本信息</h2>
          <label class="mt-3 block text-xs text-ink-soft">
            模板名
            <input
              class="field-input mt-1"
              :value="template.name"
              @input="template.name = ($event.target as HTMLInputElement).value"
            />
          </label>
          <label class="mt-3 block text-xs text-ink-soft">
            风格形容词（最多 5 个，用顿号分隔）
            <input class="field-input mt-1" :value="adjectives" @input="adjectives = ($event.target as HTMLInputElement).value" />
          </label>
          <label class="mt-3 block text-xs text-ink-soft">
            风格分类
            <input
              class="field-input mt-1"
              :value="(template.style as any).category || ''"
              @input="template.style = { ...(template.style as any), category: ($event.target as HTMLInputElement).value }"
            />
          </label>
          <label class="mt-3 block text-xs text-ink-soft">
            调色板（用逗号分隔）
            <input class="field-input mt-1" :value="palette" @input="palette = ($event.target as HTMLInputElement).value" />
          </label>
          <label class="mt-3 flex items-center gap-3 text-xs text-ink-soft">
            背景色
            <input type="color" :value="backgroundColor" @input="backgroundColor = ($event.target as HTMLInputElement).value" />
            <input class="field-input flex-1" :value="backgroundColor" @input="backgroundColor = ($event.target as HTMLInputElement).value" />
          </label>
          <div class="mt-4 grid grid-cols-3 gap-2">
            <button
              v-for="texture in BACKGROUND_TEXTURES"
              :key="texture.id"
              type="button"
              class="border p-2 text-left text-[10px]"
              :class="backgroundTexture === texture.id ? 'border-ink bg-ink/5' : 'border-warm-300'"
              @click="backgroundTexture = texture.id"
            >
              <span
                class="mb-1 block h-8 border border-black/5"
                :style="backgroundTextureStyle(backgroundColor, texture.id, textureIntensity, textureScale)"
              ></span>
              {{ texture.label }}
            </button>
          </div>
          <label class="mt-3 block text-xs text-ink-soft">
            纹理强度 {{ Math.round(textureIntensity * 100) }}%
            <input
              class="mt-2 w-full"
              type="range"
              min="0"
              max="0.45"
              step="0.01"
              :value="textureIntensity"
              @input="textureIntensity = Number(($event.target as HTMLInputElement).value)"
            />
          </label>
          <label class="mt-2 block text-xs text-ink-soft">
            纹理尺度 {{ textureScale.toFixed(1) }}×
            <input
              class="mt-2 w-full"
              type="range"
              min="0.5"
              max="4"
              step="0.1"
              :value="textureScale"
              @input="textureScale = Number(($event.target as HTMLInputElement).value)"
            />
          </label>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <button class="flex w-full items-center justify-between" @click="showAdvanced = !showAdvanced">
            <h2 class="font-display text-lg">高级：生成提示词</h2>
            <span class="text-xs text-ink-faint">{{ showAdvanced ? '收起' : '展开' }}</span>
          </button>
          <label v-if="showAdvanced" class="mt-3 block text-xs text-ink-soft">
            留空时由文本模型按风格形容词与装饰意图自动生成；填写后覆盖整体画面描述。
            <textarea
              class="field-textarea mt-2 min-h-24"
              :value="template.generationPrompt || ''"
              @input="template.generationPrompt = ($event.target as HTMLTextAreaElement).value"
            ></textarea>
          </label>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">装饰意图</h2>
          <p v-if="!decorations.length" class="mt-2 text-xs text-ink-faint">暂无装饰槽位</p>
          <div v-for="item in decorations" :key="item.id" class="mt-3 grid grid-cols-[auto_1fr_1fr] gap-2">
            <span class="pt-2 font-mono text-[10px] text-ink-faint">{{ item.id }}</span>
            <label class="text-xs text-ink-soft">
              功能
              <input class="field-input mt-1" :value="item.function || ''" @input="setDecoration(item, 'function', ($event.target as HTMLInputElement).value)" />
            </label>
            <label class="text-xs text-ink-soft">
              类型
              <input class="field-input mt-1" :value="item.kind || ''" @input="setDecoration(item, 'kind', ($event.target as HTMLInputElement).value)" />
            </label>
          </div>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <div class="flex items-center justify-between">
            <h2 class="font-display text-lg">图层</h2>
            <button class="text-[10px] text-ink-faint" @click="layersOpen = !layersOpen">
              {{ layersOpen ? '收起' : '展开' }} · {{ orderedLayers.length }}
            </button>
          </div>
          <p class="mt-1 text-[10px] text-ink-faint">
            从上到下为前后层级；拖动、上移/下移调整，删除需确认。
          </p>
          <div class="mt-3 grid grid-cols-3 gap-2">
            <button class="btn-rect justify-center px-2 py-1 text-[10px]" @click="addLayer('text')">+ 文字</button>
            <button class="btn-rect justify-center px-2 py-1 text-[10px]" @click="addLayer('image')">+ 图片</button>
            <button class="btn-rect justify-center px-2 py-1 text-[10px]" @click="addLayer('shape')">+ 色块</button>
          </div>
          <div v-if="layersOpen" class="mt-3 max-h-[420px] space-y-1 overflow-auto">
            <div
              v-for="(layer, index) in orderedLayers"
              :key="layer.id"
              draggable="true"
              role="button"
              tabindex="0"
              class="flex w-full cursor-grab items-center gap-1.5 border px-2 py-2 text-xs active:cursor-grabbing"
              :class="[
                selectedLayerId === String(layer.id) ? 'border-ink bg-ink text-paper' : 'border-warm-300',
                dragOverLayerId === String(layer.id) ? 'border-t-2 border-t-sage' : '',
              ]"
              @click="selectLayer(layer)"
              @keydown.enter="selectLayer(layer)"
              @dragstart="startLayerDrag($event, layer)"
              @dragover.prevent="dragOverLayerId = String(layer.id)"
              @drop="dropLayer($event, String(layer.id))"
              @dragend="draggingLayerId = ''; dragOverLayerId = ''"
            >
              <span class="text-ink-faint">⋮⋮</span>
              <span class="min-w-0 flex-1 truncate">{{ posterRoleLabel(layer.role) || layer.id }}</span>
              <span class="font-mono text-[9px] opacity-70">z{{ layer.zIndex }}</span>
              <button
                type="button"
                class="h-6 w-6 border border-current/20 text-[11px] disabled:opacity-25"
                :disabled="index === 0"
                title="上移一层"
                @click.stop="moveLayer(String(layer.id), -1)"
                @pointerdown.stop
              >↑</button>
              <button
                type="button"
                class="h-6 w-6 border border-current/20 text-[11px] disabled:opacity-25"
                :disabled="index === orderedLayers.length - 1"
                title="下移一层"
                @click.stop="moveLayer(String(layer.id), 1)"
                @pointerdown.stop
              >↓</button>
              <button
                type="button"
                class="shrink-0 border border-red-300/60 px-2 py-1 text-[10px] text-red-700 hover:border-red-500 hover:bg-red-50 hover:text-red-800"
                :aria-label="`删除${posterRoleLabel(layer.role) || layer.id}图层`"
                @click.stop="deleteLayer(String(layer.id))"
                @pointerdown.stop
              >删除</button>
            </div>
          </div>

          <div v-if="selectedLayer" class="mt-4 space-y-3 border-t border-warm-300 pt-4">
            <div class="grid grid-cols-2 gap-2">
              <label class="text-xs text-ink-soft">
                类型
                <select class="field-input mt-1" :value="selectedLayer.type" @change="setLayer(selectedLayer, 'type', ($event.target as HTMLSelectElement).value)">
                  <option value="text">text</option>
                  <option value="image">image</option>
                  <option value="shape">shape</option>
                </select>
              </label>
              <label class="text-xs text-ink-soft">
                角色
                <select class="field-input mt-1" :value="normalizePosterRole(selectedLayer.role)" @change="setLayerRole(selectedLayer, ($event.target as HTMLSelectElement).value)">
                  <option v-for="role in POSTER_ROLE_OPTIONS" :key="role.value" :value="role.value">
                    {{ role.label }}
                  </option>
                </select>
              </label>
              <label class="text-xs text-ink-soft">
                绑定字段
                <input class="field-input mt-1" :value="selectedLayer.bindTo || ''" @input="setLayer(selectedLayer, 'bindTo', ($event.target as HTMLInputElement).value)" />
              </label>
              <label v-if="selectedLayer.type === 'image'" class="text-xs text-ink-soft">
                装饰描述
                <input class="field-input mt-1" :value="selectedLayer.description || ''" @input="setLayer(selectedLayer, 'description', ($event.target as HTMLInputElement).value)" />
              </label>
              <label
                v-if="['decoration', 'geometricPattern'].includes(normalizePosterRole(selectedLayer.role))"
                class="text-xs text-ink-soft"
              >
                装饰主次
                <select class="field-input mt-1" :value="selectedLayer.importance || 'secondary'" @change="setLayer(selectedLayer, 'importance', ($event.target as HTMLSelectElement).value)">
                  <option value="primary">主装饰</option>
                  <option value="secondary">次装饰</option>
                </select>
              </label>
              <label class="text-xs text-ink-soft">
                层级 zIndex
                <input class="field-input mt-1" type="number" :value="selectedLayer.zIndex || 0" @input="setLayer(selectedLayer, 'zIndex', Number(($event.target as HTMLInputElement).value))" />
              </label>
              <label class="text-xs text-ink-soft">
                透明度
                <input class="field-input mt-1" type="number" step="0.05" min="0" max="1" :value="selectedLayer.opacity ?? 1" @input="setLayer(selectedLayer, 'opacity', Number(($event.target as HTMLInputElement).value))" />
              </label>
              <label class="text-xs text-ink-soft">
                旋转
                <input class="field-input mt-1" type="number" :value="selectedLayer.rotation || 0" @input="setLayer(selectedLayer, 'rotation', Number(($event.target as HTMLInputElement).value))" />
              </label>
            </div>
            <div class="grid grid-cols-4 gap-2">
              <label v-for="(label, index) in ['X', 'Y', '宽', '高']" :key="label" class="text-xs text-ink-soft">
                {{ label }}
                <input
                  class="field-input mt-1"
                  type="number"
                  step="0.005"
                  :value="layerBbox(selectedLayer)[index]"
                  @input="setBbox(selectedLayer, index, ($event.target as HTMLInputElement).value)"
                />
              </label>
            </div>
            <template v-if="selectedLayer.type === 'image'">
              <label class="block text-xs text-ink-soft">
                图片资源
                <input
                  class="field-input mt-1"
                  :value="layerImageSrc(selectedLayer)"
                  placeholder="/generated/ 或 /decorations/ 本地资源"
                  @change="setLayer(selectedLayer, 'assetId', ($event.target as HTMLInputElement).value)"
                />
              </label>
              <label class="btn-rect inline-flex cursor-pointer justify-center px-3 py-1.5 text-xs">
                上传图片
                <input class="hidden" type="file" accept="image/png,image/jpeg,image/webp" @change="uploadLayerImage" />
              </label>
              <div v-if="layerImageSrc(selectedLayer)" class="flex flex-wrap gap-2">
                <button class="btn-rect px-3 py-1.5 text-xs" @click="cropOpen = true">裁剪图片</button>
                <button
                  v-if="selectedLayer.crop"
                  class="px-2 py-1 text-xs text-ink-faint hover:text-ink"
                  @click="restoreFullImage"
                >恢复完整图片</button>
              </div>
              <div class="grid grid-cols-3 gap-2">
                <label class="text-xs text-ink-soft">
                  模糊
                  <input class="field-input mt-1" type="number" min="0" :value="selectedLayer.blur || 0" @input="setLayer(selectedLayer, 'blur', Number(($event.target as HTMLInputElement).value))" />
                </label>
                <label class="flex items-center gap-2 pt-5 text-xs text-ink-soft">
                  <input type="checkbox" :checked="!!selectedLayer.flipX" @change="setLayer(selectedLayer, 'flipX', ($event.target as HTMLInputElement).checked)" />
                  水平翻转
                </label>
                <label class="flex items-center gap-2 pt-5 text-xs text-ink-soft">
                  <input type="checkbox" :checked="!!selectedLayer.flipY" @change="setLayer(selectedLayer, 'flipY', ($event.target as HTMLInputElement).checked)" />
                  垂直翻转
                </label>
              </div>
            </template>
            <label v-if="selectedLayer.type === 'shape'" class="block text-xs text-ink-soft">
              填充颜色
              <input
                class="field-input mt-1"
                :value="String(layerStyle(selectedLayer).fill || selectedLayer.fill || '#ffffff')"
                @input="setLayerStyle(selectedLayer, 'fill', ($event.target as HTMLInputElement).value)"
              />
            </label>
            <div v-if="selectedLayer.type === 'shape'" class="grid grid-cols-2 gap-2">
              <label class="text-xs text-ink-soft">
                圆角
                <input class="field-input mt-1" type="number" min="0" :value="Number(layerStyle(selectedLayer).radius || selectedLayer.radius || 0)" @input="setLayerStyle(selectedLayer, 'radius', Number(($event.target as HTMLInputElement).value))" />
              </label>
              <label class="text-xs text-ink-soft">
                模糊
                <input class="field-input mt-1" type="number" min="0" :value="Number(layerStyle(selectedLayer).blur || selectedLayer.blur || 0)" @input="setLayerStyle(selectedLayer, 'blur', Number(($event.target as HTMLInputElement).value))" />
              </label>
            </div>
            <template v-if="selectedLayer.type === 'text'">
              <label class="block text-xs text-ink-soft">
                默认文字
                <textarea class="field-textarea mt-1 min-h-16" :value="selectedLayer.defaultText || ''" @input="setDefaultText(selectedLayer, ($event.target as HTMLTextAreaElement).value)"></textarea>
              </label>
              <label class="block text-xs text-ink-soft">
                字体
                <select
                  class="field-input mt-1"
                  :value="String(layerStyle(selectedLayer).fontId || 'sans')"
                  @change="setLayerFont(selectedLayer, ($event.target as HTMLSelectElement).value)"
                >
                  <optgroup v-for="group in FONT_GROUPS" :key="group.id" :label="group.label">
                    <option v-for="font in group.fonts" :key="`${group.id}-${font.id}`" :value="font.id">
                      {{ font.label }} · {{ font.description }}
                    </option>
                  </optgroup>
                </select>
              </label>
              <div class="grid grid-cols-2 gap-2">
                <label class="text-xs text-ink-soft">
                  字号
                  <input class="field-input mt-1" type="number" :value="layerStyle(selectedLayer).fontSize || 40" @input="setLayerStyle(selectedLayer, 'fontSize', Number(($event.target as HTMLInputElement).value))" />
                </label>
                <label class="text-xs text-ink-soft">
                  字重
                  <input class="field-input mt-1" type="number" step="100" :value="layerStyle(selectedLayer).fontWeight || 400" @input="setLayerStyle(selectedLayer, 'fontWeight', Number(($event.target as HTMLInputElement).value))" />
                </label>
                <label class="text-xs text-ink-soft">
                  颜色
                  <input class="field-input mt-1" :value="layerStyle(selectedLayer).color || '#222222'" @input="setLayerStyle(selectedLayer, 'color', ($event.target as HTMLInputElement).value)" />
                </label>
                <label class="text-xs text-ink-soft">
                  对齐
                  <select class="field-input mt-1" :value="layerStyle(selectedLayer).textAlign || 'left'" @change="setLayerStyle(selectedLayer, 'textAlign', ($event.target as HTMLSelectElement).value)">
                    <option value="left">left</option>
                    <option value="center">center</option>
                    <option value="right">right</option>
                  </select>
                </label>
              </div>
              <label class="block text-xs text-ink-soft">
                文字方向
                <select
                  class="field-input mt-1"
                  :value="String(layerStyle(selectedLayer).writingMode || 'horizontal')"
                  @change="setWritingMode(selectedLayer, ($event.target as HTMLSelectElement).value)"
                >
                  <option value="horizontal">横排</option>
                  <option value="vertical">中文竖排</option>
                </select>
              </label>
              <div class="grid grid-cols-2 gap-2">
                <label class="text-xs text-ink-soft">
                  行高
                  <input class="field-input mt-1" type="number" min="0" :value="Number(layerStyle(selectedLayer).lineHeight || layerStyle(selectedLayer).fontSize || 40)" @input="setLayerStyle(selectedLayer, 'lineHeight', Number(($event.target as HTMLInputElement).value))" />
                </label>
                <label class="text-xs text-ink-soft">
                  字间距
                  <input class="field-input mt-1" type="number" step="0.5" :value="Number(layerStyle(selectedLayer).letterSpacing || 0)" @input="setLayerStyle(selectedLayer, 'letterSpacing', Number(($event.target as HTMLInputElement).value))" />
                </label>
              </div>
              <label class="block text-xs text-ink-soft">
                垂直对齐
                <select class="field-input mt-1" :value="String(layerStyle(selectedLayer).verticalAlign || 'top')" @change="setLayerStyle(selectedLayer, 'verticalAlign', ($event.target as HTMLSelectElement).value)">
                  <option value="top">顶部</option>
                  <option value="middle">居中</option>
                  <option value="bottom">底部</option>
                </select>
              </label>
            </template>
          </div>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">字段</h2>
          <div v-for="field in fields" :key="field.key" class="mt-3 grid grid-cols-[auto_1fr_90px_90px] items-end gap-2">
            <span class="pb-2 font-mono text-[10px] text-ink-faint">{{ field.key }}</span>
            <label class="text-xs text-ink-soft">
              标签
              <input class="field-input mt-1" :value="field.label || ''" @input="setField(field, 'label', ($event.target as HTMLInputElement).value)" />
            </label>
            <label class="text-xs text-ink-soft">
              字数上限
              <input class="field-input mt-1" type="number" :value="field.maxChars || 0" @input="setField(field, 'maxChars', Number(($event.target as HTMLInputElement).value))" />
            </label>
            <label class="text-xs text-ink-soft">
              条数上限
              <input class="field-input mt-1" type="number" :value="field.maxItems || 0" @input="setField(field, 'maxItems', Number(($event.target as HTMLInputElement).value))" />
            </label>
          </div>
        </section>
      </aside>
    </main>
    <ImageCropDialog
      v-if="selectedLayer?.type === 'image' && layerImageSrc(selectedLayer)"
      :open="cropOpen"
      :src="assetUrl(layerImageSrc(selectedLayer))"
      :crop="selectedLayer.crop"
      @close="cropOpen = false"
      @apply="applyImageCrop"
    />
  </div>
</template>
