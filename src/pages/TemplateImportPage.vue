<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { FONT_GROUPS } from '@/data/fonts'
import {
  POSTER_ROLE_OPTIONS,
  normalizePosterRole,
  posterRoleLabel,
} from '@/data/posterRoles'
import {
  analyzeReferencePoster,
  assetUrl,
  compilePosterTemplate,
  deletePosterTemplate,
  fetchPosterTemplate,
  listPosterTemplates,
  savePosterTemplate,
  updatePosterTemplate,
  uploadEditorAsset,
  type PosterAnalysis,
  type PosterObservation,
  type PosterTemplate,
  type PosterTemplateSummary,
} from '@/services/posterApi'
import {
  BACKGROUND_TEXTURES,
  backgroundTextureStyle,
} from '@/utils/backgroundTexture'
import { referenceProductColor } from '@/utils/color'
import { copyLayer, pasteLayer } from '@/utils/layerClipboard'
import { applyLayerPriority } from '@/utils/layerPriority'
import { resizeRotatedBox, type ResizeDirection } from '@/utils/layerGeometry'
import ImageCropDialog from '@/components/studio/ImageCropDialog.vue'

type TextStyleKey =
  | 'fontId'
  | 'fontSize'
  | 'fontWeight'
  | 'color'
  | 'textAlign'
  | 'writingMode'
  | 'lineHeight'
  | 'letterSpacing'
  | 'verticalAlign'

const STORAGE_KEY = 'smartmerch:poster-analysis'
const roleOptions = POSTER_ROLE_OPTIONS
const resizeDirections: ResizeDirection[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
const handleClasses: Record<ResizeDirection, string> = {
  nw: '-left-1.5 -top-1.5 cursor-nwse-resize',
  n: 'left-1/2 -top-1.5 -translate-x-1/2 cursor-ns-resize',
  ne: '-right-1.5 -top-1.5 cursor-nesw-resize',
  e: '-right-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize',
  se: '-right-1.5 -bottom-1.5 cursor-nwse-resize',
  s: 'left-1/2 -bottom-1.5 -translate-x-1/2 cursor-ns-resize',
  sw: '-left-1.5 -bottom-1.5 cursor-nesw-resize',
  w: '-left-1.5 top-1/2 -translate-y-1/2 cursor-ew-resize',
}

const file = ref<File | null>(null)
const localPreview = ref('')
const analysis = ref<PosterAnalysis | null>(null)
const template = ref<PosterTemplate | null>(null)
const savedTemplates = ref<PosterTemplateSummary[]>([])
const templateName = ref('我的参考海报模板')
const renamingTemplateId = ref('')
const renameDraft = ref('')
const deletingTemplateId = ref('')
const selectedId = ref<string | null>(null)
const draggingLayerId = ref<string | null>(null)
const dragOverLayerId = ref<string | null>(null)
const layersOpen = ref(false)
const history = ref<PosterAnalysis[]>([])
const future = ref<PosterAnalysis[]>([])
const guides = ref<Array<{ axis: 'x' | 'y'; position: number }>>([])
const cropOpen = ref(false)
const posterRef = ref<HTMLElement | null>(null)
const posterStageRef = ref<HTMLElement | null>(null)
const posterNaturalRatio = ref(0)
const posterFit = ref<{ width: number; height: number } | null>(null)
const analyzing = ref(false)
const compiling = ref(false)
const error = ref('')
const savedMessage = ref('')
const router = useRouter()

const previewUrl = computed(() => analysis.value?.sourceUrl
  ? assetUrl(analysis.value.sourceUrl)
  : localPreview.value)
const posterAspectRatio = computed(() => {
  if (posterNaturalRatio.value > 0) return posterNaturalRatio.value
  const width = Number(analysis.value?.canvas.width || 0)
  const height = Number(analysis.value?.canvas.height || 0)
  return width > 0 && height > 0 ? width / height : 0.75
})
let posterResizeObserver: ResizeObserver | null = null
let posterFitFrame: number | null = null

function updatePosterFit() {
  posterFitFrame = null
  const stage = posterStageRef.value
  if (!stage || !window.matchMedia('(min-width: 1280px)').matches) {
    posterFit.value = null
    return
  }
  const style = window.getComputedStyle(stage)
  const availableWidth = stage.clientWidth
    - Number.parseFloat(style.paddingLeft)
    - Number.parseFloat(style.paddingRight)
  const availableHeight = stage.clientHeight
    - Number.parseFloat(style.paddingTop)
    - Number.parseFloat(style.paddingBottom)
  const ratio = posterAspectRatio.value
  if (availableWidth <= 0 || availableHeight <= 0 || ratio <= 0) return
  const height = Math.max(1, Math.floor(Math.min(availableHeight, availableWidth / ratio)))
  const width = Math.max(1, Math.floor(height * ratio))
  if (
    !posterFit.value
    || posterFit.value.width !== width
    || posterFit.value.height !== height
  ) {
    posterFit.value = { width, height }
  }
}

function schedulePosterFit() {
  if (posterFitFrame !== null) window.cancelAnimationFrame(posterFitFrame)
  posterFitFrame = window.requestAnimationFrame(updatePosterFit)
}

function onPosterImageLoad(event: Event) {
  const image = event.target as HTMLImageElement
  if (image.naturalWidth > 0 && image.naturalHeight > 0) {
    posterNaturalRatio.value = image.naturalWidth / image.naturalHeight
  }
  schedulePosterFit()
}

watch(previewUrl, async () => {
  posterNaturalRatio.value = 0
  posterFit.value = null
  await nextTick()
  schedulePosterFit()
})

watch(posterStageRef, (stage, previous) => {
  if (posterResizeObserver) {
    if (previous) posterResizeObserver.unobserve(previous)
    if (stage) posterResizeObserver.observe(stage)
  } else if (stage && typeof ResizeObserver !== 'undefined') {
    posterResizeObserver = new ResizeObserver(schedulePosterFit)
    posterResizeObserver.observe(stage)
  }
  schedulePosterFit()
})
const selected = computed(() => analysis.value?.observations.find(
  (item) => item.id === selectedId.value,
) ?? null)
const orderedObservations = computed(() => analysis.value
  ? [...analysis.value.observations].sort((a, b) => (b.zIndex || 0) - (a.zIndex || 0))
  : [])
const overlappingObservations = computed(() => {
  const active = selected.value
  if (!active || !analysis.value) return []
  const activeBounds = rotatedBounds(active)
  return analysis.value.observations
    .filter((item) => (
      item.id !== active.id
      && overlapsBounds(activeBounds, rotatedBounds(item))
    ))
    .sort((a, b) => Number(b.zIndex || 0) - Number(a.zIndex || 0))
})
const selectedFontId = computed(() => String(selected.value?.style?.fontId || 'sans'))
const backgroundColor = computed(() => {
  const palette = Array.isArray(analysis.value?.style?.palette)
    ? analysis.value.style.palette
    : []
  return String(analysis.value?.background?.color || palette[0] || '#f5f5f5')
})
const backgroundTexture = computed(() => String(
  analysis.value?.background?.texture || 'none',
))
const backgroundTextureIntensity = computed(() => Number(
  analysis.value?.background?.textureIntensity ?? 0.12,
))
const backgroundTextureScale = computed(() => Number(
  analysis.value?.background?.textureScale ?? 1,
))
const backgroundPreviewStyle = computed(() => backgroundTextureStyle(
  backgroundColor.value,
  backgroundTexture.value,
  backgroundTextureIntensity.value,
  backgroundTextureScale.value,
))
const productReferenceColor = computed(() => referenceProductColor(
  analysis.value?.style,
  backgroundColor.value,
))

function replaceLocalPreview(url: string) {
  if (localPreview.value.startsWith('blob:')) URL.revokeObjectURL(localPreview.value)
  localPreview.value = url
}

function roleLabel(value: string | undefined) {
  return posterRoleLabel(value)
}

function normalizeObservationBbox(observation: PosterObservation) {
  const canvas = analysis.value?.canvas
  const canvasWidth = Number(canvas?.width || 1080)
  const canvasHeight = Number(canvas?.height || 1440)
  const source = Array.isArray(observation.bbox) && observation.bbox.length === 4
    ? observation.bbox.map(Number)
    : [0.2, 0.2, 0.3, 0.1]
  let bbox = source.every(Number.isFinite)
    ? [...source]
    : [0.2, 0.2, 0.3, 0.1]
  const normalizedLike = (
    Math.max(...bbox.map((value) => Math.abs(value))) <= 2.000001
    && bbox[2] <= 1.500001
    && bbox[3] <= 1.500001
  )
  if (!normalizedLike) {
    if (
      bbox.every((value) => value >= 0 && value <= 100)
      && bbox[0] + bbox[2] <= 100.000001
      && bbox[1] + bbox[3] <= 100.000001
    ) {
      bbox = bbox.map((value) => value / 100)
    } else {
      bbox = [
        bbox[0] / canvasWidth,
        bbox[1] / canvasHeight,
        bbox[2] / canvasWidth,
        bbox[3] / canvasHeight,
      ]
    }
  }
  let width = Math.max(0.02, Number(bbox[2]) || 0.02)
  let height = Math.max(0.02, Number(bbox[3]) || 0.02)
  let centerX = Number(bbox[0]) + width / 2
  let centerY = Number(bbox[1]) + height / 2
  centerX = Math.max(0, Math.min(1, centerX))
  centerY = Math.max(0, Math.min(1, centerY))
  observation.bbox = [
    Math.round((centerX - width / 2) * 1_000_000) / 1_000_000,
    Math.round((centerY - height / 2) * 1_000_000) / 1_000_000,
    Math.round(width * 1_000_000) / 1_000_000,
    Math.round(height * 1_000_000) / 1_000_000,
  ]
}

function normalizeObservations() {
  if (!analysis.value) return
  analysis.value.observations.forEach((observation, index) => {
    normalizeObservationBbox(observation)
    observation.zIndex = Number(observation.zIndex || index + 1)
    observation.opacity = Number(observation.opacity ?? 1)
    observation.rotation = Number(observation.rotation || 0)
    observation.style = observation.style || {}
    inferWritingMode(observation)
  })
  const palette = Array.isArray(analysis.value.style?.palette)
    ? analysis.value.style.palette
    : []
  analysis.value.background = {
    ...(analysis.value.background || {}),
    mode: 'solid',
    color: String(analysis.value.background?.color || palette[0] || '#f5f5f5'),
    texture: String(analysis.value.background?.texture || 'none'),
    textureIntensity: Math.max(
      0,
      Math.min(0.45, Number(analysis.value.background?.textureIntensity ?? 0.12)),
    ),
    textureScale: Math.max(
      0.5,
      Math.min(4, Number(analysis.value.background?.textureScale ?? 1)),
    ),
  }
}

function inferWritingMode(observation: PosterObservation) {
  if (observation.type !== 'text') return
  if (
    observation.style?.writingModeSource === 'manual'
    || observation.style?.writingModeSource === 'vision'
  ) return
  if (
    observation.style?.writingMode === 'horizontal'
    || observation.style?.writingMode === 'vertical'
  ) {
    observation.style = {
      ...(observation.style || {}),
      writingModeSource: 'vision',
    }
    return
  }
  observation.style = {
    ...(observation.style || {}),
    writingModeSource: 'inferred',
    writingMode: observation.bbox[3] > observation.bbox[2] * 1.6
      ? 'vertical'
      : 'horizontal',
  }
}

function updateBackgroundColor(color: string) {
  if (!analysis.value) return
  checkpoint()
  analysis.value.background = {
    ...(analysis.value.background || {}),
    mode: 'solid',
    color,
  }
  saveAnalysis()
}

function updateBackgroundTexture(texture: string) {
  if (!analysis.value) return
  checkpoint()
  analysis.value.background = {
    ...(analysis.value.background || {}),
    texture,
  }
  saveAnalysis()
}

function updateBackgroundTextureNumber(
  key: 'textureIntensity' | 'textureScale',
  value: string,
) {
  if (!analysis.value) return
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return
  checkpoint()
  analysis.value.background = {
    ...(analysis.value.background || {}),
    [key]: key === 'textureIntensity'
      ? Math.max(0, Math.min(0.45, parsed))
      : Math.max(0.5, Math.min(4, parsed)),
  }
  saveAnalysis()
}

async function pickBackgroundColor() {
  const EyeDropperClass = (window as typeof window & {
    EyeDropper?: new () => { open: () => Promise<{ sRGBHex: string }> }
  }).EyeDropper
  if (!EyeDropperClass) {
    error.value = '当前浏览器不支持屏幕吸管，请使用颜色选择器。'
    return
  }
  try {
    const result = await new EyeDropperClass().open()
    updateBackgroundColor(result.sRGBHex)
  } catch {
    // User cancelled the native picker.
  }
}

function restoreAnalysis() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (!saved) return
    analysis.value = JSON.parse(saved) as PosterAnalysis
    normalizeObservations()
    history.value = []
    future.value = []
    templateName.value = `${analysis.value.style?.category || '参考海报'}模板`
    savedMessage.value = '已恢复上次保存的解析'
  } catch {
    localStorage.removeItem(STORAGE_KEY)
  }
}

function saveAnalysis() {
  if (!analysis.value) return
  localStorage.setItem(STORAGE_KEY, JSON.stringify(analysis.value))
  savedMessage.value = `已保存 ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`
}

function checkpoint() {
  if (!analysis.value) return
  history.value.push(JSON.parse(JSON.stringify(analysis.value)) as PosterAnalysis)
  if (history.value.length > 40) history.value.shift()
  future.value = []
}

function restoreSnapshot(snapshot: PosterAnalysis) {
  analysis.value = JSON.parse(JSON.stringify(snapshot)) as PosterAnalysis
  normalizeObservations()
  if (!analysis.value.observations.some((item) => item.id === selectedId.value)) {
    selectedId.value = orderedObservations.value[0]?.id ?? null
  }
  template.value = null
  saveAnalysis()
}

function undo() {
  const previous = history.value.pop()
  if (!previous || !analysis.value) return
  future.value.push(JSON.parse(JSON.stringify(analysis.value)) as PosterAnalysis)
  restoreSnapshot(previous)
}

function redo() {
  const next = future.value.pop()
  if (!next || !analysis.value) return
  history.value.push(JSON.parse(JSON.stringify(analysis.value)) as PosterAnalysis)
  restoreSnapshot(next)
}

async function loadTemplateLibrary() {
  try {
    savedTemplates.value = await listPosterTemplates()
  } catch {
    savedTemplates.value = []
  }
}

async function openSavedTemplate(templateId: string) {
  try {
    template.value = await fetchPosterTemplate(templateId)
    savedMessage.value = `已加载模板：${template.value.name}`
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '模板加载失败'
  }
}

function editSavedTemplate(templateId: string) {
  void router.push(`/template-editor/${encodeURIComponent(templateId)}`)
}

function beginRename(item: PosterTemplateSummary) {
  renamingTemplateId.value = item.templateId
  renameDraft.value = item.name
}

async function confirmRename(item: PosterTemplateSummary) {
  const name = renameDraft.value.trim()
  if (!name || renamingTemplateId.value !== item.templateId) return
  error.value = ''
  try {
    const full = await fetchPosterTemplate(item.templateId)
    full.name = name
    const saved = await updatePosterTemplate(item.templateId, full)
    item.name = saved.name
    if (template.value?.templateId === saved.templateId) {
      template.value.name = saved.name
    }
    renamingTemplateId.value = ''
    renameDraft.value = ''
    savedMessage.value = `模板已重命名为：${saved.name}`
    await loadTemplateLibrary()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '模板重命名失败'
  }
}

async function deleteSavedTemplate(item: PosterTemplateSummary) {
  if (item.builtin || deletingTemplateId.value) return
  if (!window.confirm(`确定删除模板「${item.name}」吗？删除后无法恢复，已有作品不受影响。`)) return
  deletingTemplateId.value = item.templateId
  error.value = ''
  try {
    await deletePosterTemplate(item.templateId)
    savedTemplates.value = savedTemplates.value.filter(
      (template) => template.templateId !== item.templateId,
    )
    if (template.value?.templateId === item.templateId) {
      template.value = null
    }
    if (renamingTemplateId.value === item.templateId) {
      renamingTemplateId.value = ''
      renameDraft.value = ''
    }
    savedMessage.value = `模板已删除：${item.name}`
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '删除模板失败'
  } finally {
    deletingTemplateId.value = ''
  }
}

function chooseFile(event: Event) {
  const selectedFile = (event.target as HTMLInputElement).files?.[0]
  if (!selectedFile) return
  file.value = selectedFile
  analysis.value = null
  template.value = null
  selectedId.value = null
  history.value = []
  future.value = []
  error.value = ''
  savedMessage.value = ''
  replaceLocalPreview(URL.createObjectURL(selectedFile))
}

async function analyze() {
  if (!file.value || analyzing.value) return
  analyzing.value = true
  error.value = ''
  template.value = null
  try {
    const result = await analyzeReferencePoster(file.value)
    result.generationPrompt = result.generationPrompt || ''
    analysis.value = result
    normalizeObservations()
    history.value = []
    future.value = []
    selectedId.value = result.observations[0]?.id ?? null
    templateName.value = `${String(result.style?.category || '参考海报')}模板`
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '参考海报解析失败'
  } finally {
    analyzing.value = false
  }
}

function updateRole(id: string, role: string) {
  const target = analysis.value?.observations.find((item) => item.id === id)
  if (target) {
    checkpoint()
    target.roleCandidate = normalizePosterRole(role)
    if (role === 'decoration' && !target.importance) {
      target.importance = 'secondary'
    }
    if (role === 'colorBlock') {
      target.fill = productReferenceColor.value
      target.style = {
        ...(target.style || {}),
        fill: productReferenceColor.value,
      }
    }
    applyPriorityOrder()
    saveAnalysis()
  }
}

function updateColorBlockFill(id: string, color: string) {
  updateObservation(id, (item) => {
    item.fill = color
    item.style = { ...(item.style || {}), fill: color }
  })
}

function updateImportance(id: string, importance: 'primary' | 'secondary') {
  const target = analysis.value?.observations.find((item) => item.id === id)
  if (target) {
    checkpoint()
    target.importance = importance
    saveAnalysis()
  }
}

function addObservation(type: 'text' | 'image' | 'shape') {
  if (!analysis.value) return
  checkpoint()
  const highestZ = Math.max(0, ...analysis.value.observations.map(
    (item) => Number(item.zIndex || 0),
  ))
  const id = `manual_${type}_${Date.now()}`
  const observation: PosterObservation = type === 'text'
    ? {
        id,
        type: 'text',
        roleCandidate: 'unknown',
        text: '新文字',
        bbox: [0.2, 0.2, 0.3, 0.1],
        rotation: 0,
        zIndex: highestZ + 1,
        opacity: 1,
        description: '',
        confidence: 1,
        reviewRequired: false,
        style: {
          fontId: 'sans',
          fontSize: 40,
          referenceFontSize: 40,
          fontSizeSource: 'template',
          fontWeight: 700,
          color: '#222222',
          textAlign: 'left',
        },
      }
    : type === 'image'
      ? {
        id,
        type: 'image',
        roleCandidate: 'decoration',
        description: '',
        importance: 'secondary',
        text: '',
        bbox: [0.2, 0.2, 0.3, 0.3],
        rotation: 0,
        zIndex: highestZ + 1,
        opacity: 1,
        confidence: 1,
        reviewRequired: false,
        style: {},
      }
      : {
        id,
        type: 'shape',
        roleCandidate: 'colorBlock',
        description: '',
        text: '',
        bbox: [0.2, 0.2, 0.3, 0.18],
        rotation: 0,
        zIndex: highestZ + 1,
        opacity: 1,
        confidence: 1,
        reviewRequired: false,
        fill: productReferenceColor.value,
        style: { fill: productReferenceColor.value, shape: 'rect' },
      }
  analysis.value.observations.push(observation)
  applyPriorityOrder()
  selectedId.value = id
  saveAnalysis()
}

function deleteObservation(id: string) {
  if (!analysis.value) return
  const target = analysis.value.observations.find((item) => item.id === id)
  if (!target) return
  const label = roleOptions.find((item) => item.value === target.roleCandidate)?.label
    || target.roleCandidate
    || target.id
  if (!window.confirm(`确定删除「${label}」图层吗？`)) return
  checkpoint()
  analysis.value.observations = analysis.value.observations.filter(
    (item) => item.id !== id,
  )
  if (selectedId.value === id) {
    selectedId.value = orderedObservations.value[0]?.id ?? null
  }
  template.value = null
  saveAnalysis()
}

function updateText(id: string, value: string) {
  updateObservation(id, (item) => {
    item.text = value
  })
}

async function uploadObservationImage(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !selected.value || selected.value.type !== 'image') return
  try {
    const asset = await uploadEditorAsset(file)
    updateObservation(selected.value.id, (item) => {
      item.assetId = asset.url
    })
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '图片上传失败'
  }
}

function observationImageCropStyle(observation: PosterObservation) {
  const crop = observation.crop ?? { x: 0, y: 0, width: 1, height: 1 }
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

function applyObservationCrop(crop: { x: number; y: number; width: number; height: number }) {
  if (!selected.value) return
  updateObservation(selected.value.id, (item) => {
    item.crop = crop
  })
  cropOpen.value = false
}

function restoreObservationImage() {
  if (!selected.value) return
  updateObservation(selected.value.id, (item) => {
    delete item.crop
  })
}

function updateType(id: string, type: PosterObservation['type']) {
  updateObservation(id, (item) => {
    item.type = type
    if (type === 'text' && !item.style) {
      item.style = {
        fontId: 'sans',
        fontSize: 40,
        referenceFontSize: 40,
        fontSizeSource: 'template',
        fontWeight: 700,
        color: '#222222',
        textAlign: 'left',
      }
    }
  })
}

function updateObservation(id: string, updater: (item: PosterObservation) => void) {
  const target = analysis.value?.observations.find((item) => item.id === id)
  if (!target) return
  checkpoint()
  updater(target)
  saveAnalysis()
}

function updateNumber(id: string, key: 'zIndex' | 'opacity' | 'rotation',
                      value: string) {
  updateObservation(id, (item) => {
    const parsed = Number(value)
    if (!Number.isFinite(parsed)) return
    if (key === 'zIndex') {
      item.zIndex = Math.round(parsed)
      if (analysis.value) {
        analysis.value.analysisMeta = {
          ...(analysis.value.analysisMeta || {}),
          layerOrderCustomized: true,
        }
      }
    }
    if (key === 'opacity') item.opacity = Math.max(0, Math.min(1, parsed))
    if (key === 'rotation') {
      item.rotation = ((parsed + 180) % 360 + 360) % 360 - 180
    }
  })
}

function updateBox(id: string, index: number, percentage: string) {
  updateObservation(id, (item) => {
    const value = Math.max(0, Math.min(100, Number(percentage))) / 100
    const bbox = [...item.bbox]
    if (index < 2) {
      bbox[index] = Math.min(value, 1 - bbox[index + 2])
    } else {
      bbox[index] = Math.max(0.02, Math.min(value, 1 - bbox[index - 2]))
    }
    item.bbox = bbox as [number, number, number, number]
    inferWritingMode(item)
  })
}

function updateStyle(id: string, key: TextStyleKey, value: string | number) {
  updateObservation(id, (item) => {
    item.style = item.style || {}
    item.style[key] = ['fontSize', 'fontWeight', 'lineHeight', 'letterSpacing'].includes(key)
      ? Number(value)
      : value
    if (key === 'fontId') {
      item.style.fontSelection = 'manual'
    }
    if (key === 'writingMode') {
      item.style.writingModeSource = 'manual'
    }
    if (key === 'fontSize') {
      item.style.referenceFontSize = Number(value)
      item.style.fontSizeSource = 'template'
    }
  })
}

function selectObservation(id: string) {
  selectedId.value = id
}

function applyPriorityOrder() {
  if (!analysis.value) return
  analysis.value.observations = applyLayerPriority(analysis.value.observations)
  analysis.value.analysisMeta = {
    ...(analysis.value.analysisMeta || {}),
    layerOrderCustomized: false,
  }
}

function applyObservationOrder(next: PosterObservation[], manual = false) {
  if (!analysis.value) return
  next.forEach((item, index) => {
    item.zIndex = next.length - index
  })
  analysis.value.observations = next
  if (manual) {
    analysis.value.analysisMeta = {
      ...(analysis.value.analysisMeta || {}),
      layerOrderCustomized: true,
    }
  }
  saveAnalysis()
}

function moveObservation(id: string, offset: -1 | 1) {
  const next = [...orderedObservations.value]
  const sourceIndex = next.findIndex((item) => item.id === id)
  const targetIndex = sourceIndex + offset
  if (sourceIndex < 0 || targetIndex < 0 || targetIndex >= next.length) return
  checkpoint()
  const [moved] = next.splice(sourceIndex, 1)
  next.splice(targetIndex, 0, moved)
  applyObservationOrder(next, true)
  selectedId.value = id
}

function rotatedBounds(observation: PosterObservation) {
  const canvasWidth = Number(analysis.value?.canvas.width || 1)
  const canvasHeight = Number(analysis.value?.canvas.height || 1)
  const angle = Number(observation.rotation || 0) * Math.PI / 180
  const cosine = Math.abs(Math.cos(angle))
  const sine = Math.abs(Math.sin(angle))
  const halfWidth = (
    observation.bbox[2] * canvasWidth * cosine
    + observation.bbox[3] * canvasHeight * sine
  ) / 2 / canvasWidth
  const halfHeight = (
    observation.bbox[2] * canvasWidth * sine
    + observation.bbox[3] * canvasHeight * cosine
  ) / 2 / canvasHeight
  const centerX = observation.bbox[0] + observation.bbox[2] / 2
  const centerY = observation.bbox[1] + observation.bbox[3] / 2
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

function pointInsideObservation(
  event: PointerEvent,
  observation: PosterObservation,
) {
  if (!posterRef.value || !analysis.value) return false
  const bounds = posterRef.value.getBoundingClientRect()
  const canvasWidth = Number(analysis.value.canvas.width || 1)
  const canvasHeight = Number(analysis.value.canvas.height || 1)
  const x = (
    (event.clientX - bounds.left) / bounds.width
    - (observation.bbox[0] + observation.bbox[2] / 2)
  ) * canvasWidth
  const y = (
    (event.clientY - bounds.top) / bounds.height
    - (observation.bbox[1] + observation.bbox[3] / 2)
  ) * canvasHeight
  const angle = -Number(observation.rotation || 0) * Math.PI / 180
  const localX = x * Math.cos(angle) - y * Math.sin(angle)
  const localY = x * Math.sin(angle) + y * Math.cos(angle)
  return (
    Math.abs(localX) <= observation.bbox[2] * canvasWidth / 2
    && Math.abs(localY) <= observation.bbox[3] * canvasHeight / 2
  )
}

function snapObservationPosition(
  origin: number[],
  deltaX: number,
  deltaY: number,
  observation: PosterObservation,
  previewWidth: number,
  previewHeight: number,
) {
  const active = rotatedBounds({
    ...observation,
    bbox: [
      origin[0] + deltaX,
      origin[1] + deltaY,
      origin[2],
      origin[3],
    ],
  })
  const targetsX = [0, 0.5, 1]
  const targetsY = [0, 0.5, 1]
  for (const item of analysis.value?.observations || []) {
    if (item.id === observation.id) continue
    const bounds = rotatedBounds(item)
    targetsX.push(bounds.left, (bounds.left + bounds.right) / 2, bounds.right)
    targetsY.push(bounds.top, (bounds.top + bounds.bottom) / 2, bounds.bottom)
  }
  const nearest = (anchors: number[], targets: number[], threshold: number) => {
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
  const xSnap = nearest(
    [active.left, (active.left + active.right) / 2, active.right],
    targetsX,
    8 / Math.max(1, previewWidth),
  )
  const ySnap = nearest(
    [active.top, (active.top + active.bottom) / 2, active.bottom],
    targetsY,
    8 / Math.max(1, previewHeight),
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

function beginObservationInteraction(
  event: PointerEvent,
  hitObservation: PosterObservation,
) {
  if (event.button !== 0) return
  const active = selected.value
  if (
    active
    && active.id !== hitObservation.id
    && pointInsideObservation(event, active)
  ) {
    startMove(event, active)
    return
  }
  startMove(event, hitObservation)
}

function startMove(event: PointerEvent, observation: PosterObservation) {
  if (event.button !== 0 || !posterRef.value) return
  if ((event.target as HTMLElement).dataset.resize
      || (event.target as HTMLElement).dataset.rotate) return
  event.preventDefault()
  event.stopPropagation()
  selectedId.value = observation.id
  const bounds = posterRef.value.getBoundingClientRect()
  const startX = event.clientX
  const startY = event.clientY
  const origin = [...observation.bbox]
  let changed = false
  const move = (next: PointerEvent) => {
    const rawDeltaX = (next.clientX - startX) / bounds.width
    const rawDeltaY = (next.clientY - startY) / bounds.height
    const snapped = snapObservationPosition(
      origin,
      rawDeltaX,
      rawDeltaY,
      observation,
      bounds.width,
      bounds.height,
    )
    const nextBbox: [number, number, number, number] = [
      Math.max(
        -origin[2] / 2,
        Math.min(1 - origin[2] / 2, origin[0] + snapped.deltaX),
      ),
      Math.max(
        -origin[3] / 2,
        Math.min(1 - origin[3] / 2, origin[1] + snapped.deltaY),
      ),
      origin[2],
      origin[3],
    ]
    if (!changed && nextBbox.some((value, index) => value !== observation.bbox[index])) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    observation.bbox = nextBbox
    guides.value = snapped.guides
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    guides.value = []
    if (changed) saveAnalysis()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
}

function startResize(event: PointerEvent, observation: PosterObservation,
                     direction: ResizeDirection) {
  if (!posterRef.value) return
  event.preventDefault()
  event.stopPropagation()
  selectedId.value = observation.id
  const bounds = posterRef.value.getBoundingClientRect()
  const startX = event.clientX
  const startY = event.clientY
  const origin = [...observation.bbox]
  const rotation = Number(observation.rotation || 0) * Math.PI / 180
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
      rotation: Number(observation.rotation || 0),
      minWidth: 0.02,
      minHeight: 0.02,
      centerBounds: { width: 1, height: 1 },
      coordinateScale: {
        x: Number(analysis.value?.canvas.width || 1),
        y: Number(analysis.value?.canvas.height || 1),
      },
    })
    if (!changed && nextBbox.some((value, index) => value !== observation.bbox[index])) {
      checkpoint()
      changed = true
    }
    if (!changed) return
    observation.bbox = nextBbox
    inferWritingMode(observation)
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    if (changed) saveAnalysis()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
}

function startRotate(event: PointerEvent, observation: PosterObservation) {
  if (!posterRef.value) return
  event.preventDefault()
  event.stopPropagation()
  selectedId.value = observation.id
  const bounds = posterRef.value.getBoundingClientRect()
  const centerX = bounds.left + (
    observation.bbox[0] + observation.bbox[2] / 2
  ) * bounds.width
  const centerY = bounds.top + (
    observation.bbox[1] + observation.bbox[3] / 2
  ) * bounds.height
  const startAngle = Math.atan2(
    event.clientY - centerY,
    event.clientX - centerX,
  ) * 180 / Math.PI
  const initialRotation = Number(observation.rotation || 0)
  let changed = false
  const move = (next: PointerEvent) => {
    const angle = Math.atan2(
      next.clientY - centerY,
      next.clientX - centerX,
    ) * 180 / Math.PI
    let rotation = initialRotation + angle - startAngle
    if (next.shiftKey) rotation = Math.round(rotation / 15) * 15
    rotation = ((rotation + 180) % 360 + 360) % 360 - 180
    const nextRotation = Math.round(rotation * 10) / 10
    if (!changed && nextRotation !== initialRotation) {
      checkpoint()
      changed = true
    }
    if (changed) observation.rotation = nextRotation
  }
  const end = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', end)
    if (changed) saveAnalysis()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', end)
}

function startLayerDrag(event: DragEvent, id: string) {
  draggingLayerId.value = id
  selectedId.value = id
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', id)
  }
}

function onKeydown(event: KeyboardEvent) {
  const target = event.target
  if (target instanceof HTMLElement && target.matches('input, textarea, select, [contenteditable="true"]')) return
  if (event.key === 'Delete' || event.key === 'Backspace') {
    if (selected.value) {
      event.preventDefault()
      deleteObservation(selected.value.id)
    }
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
    if (!selected.value) return
    event.preventDefault()
    copyLayer(selected.value)
    return
  }
  if (key !== 'v' || !analysis.value) return
  const pasted = pasteLayer<PosterObservation>('observation')
  if (!pasted) return
  event.preventDefault()
  checkpoint()
  analysis.value.observations.push(pasted)
  selectedId.value = pasted.id
  template.value = null
  saveAnalysis()
}

function dropLayer(event: DragEvent, targetId: string) {
  event.preventDefault()
  const sourceId = draggingLayerId.value
  draggingLayerId.value = null
  dragOverLayerId.value = null
  if (!sourceId || sourceId === targetId || !analysis.value) return
  checkpoint()
  const layers = [...orderedObservations.value]
  const sourceIndex = layers.findIndex((item) => item.id === sourceId)
  const [moved] = layers.splice(sourceIndex, 1)
  const targetIndex = layers.findIndex((item) => item.id === targetId)
  layers.splice(targetIndex, 0, moved)
  applyObservationOrder(layers, true)
}

async function compileTemplate() {
  if (!analysis.value || compiling.value) return
  compiling.value = true
  error.value = ''
  saveAnalysis()
  try {
    const compiled = await compilePosterTemplate(analysis.value, {
      templateId: `reference-${Date.now()}`,
      name: templateName.value.trim() || '参考海报模板',
    })
    template.value = await savePosterTemplate(compiled)
    savedMessage.value = '模板已保存到后端模板库'
    await loadTemplateLibrary()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '模板编译失败'
  } finally {
    compiling.value = false
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', schedulePosterFit)
  restoreAnalysis()
  loadTemplateLibrary()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', schedulePosterFit)
  posterResizeObserver?.disconnect()
  posterResizeObserver = null
  if (posterFitFrame !== null) window.cancelAnimationFrame(posterFitFrame)
  if (localPreview.value.startsWith('blob:')) URL.revokeObjectURL(localPreview.value)
})
</script>

<template>
  <div class="min-h-screen bg-paper text-ink xl:flex xl:h-screen xl:min-h-0 xl:flex-col xl:overflow-hidden">
    <header class="flex h-16 shrink-0 items-center justify-between border-b border-warm-300 px-5 md:px-8">
      <RouterLink to="/" class="btn-link text-sm">← 返回</RouterLink>
      <div class="text-center">
        <p class="font-display text-xl">参考海报结构化校正</p>
        <p class="font-mono text-[10px] tracking-[0.18em] text-ink-faint">POSTER → ANALYSIS → TEMPLATE</p>
      </div>
      <RouterLink to="/studio" class="btn-link text-sm">商品生成 →</RouterLink>
    </header>

    <main class="mx-auto grid w-full max-w-[1640px] gap-5 px-4 py-5 lg:grid-cols-[270px_minmax(0,1fr)] md:px-6 xl:min-h-0 xl:flex-1 xl:grid-cols-[270px_minmax(0,1fr)_310px] xl:grid-rows-[minmax(0,1fr)] xl:overflow-hidden">
      <aside class="space-y-4 xl:min-h-0 xl:overflow-y-auto xl:overscroll-contain xl:pr-1">
        <section class="border border-warm-300 bg-paper p-4">
          <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">REFERENCE POSTER</p>
          <h1 class="mt-1 font-display text-2xl">上传已有海报</h1>
          <p class="mt-2 text-xs leading-relaxed text-ink-soft">不是商品照片。上传需要学习的成品海报。</p>
          <label class="mt-4 block">
            <span class="btn-rect w-full justify-center text-xs">{{ file ? '重新选择海报' : '选择参考海报' }}</span>
            <input class="hidden" type="file" accept="image/png,image/jpeg,image/webp" @change="chooseFile" />
          </label>
          <p v-if="file" class="mt-2 truncate text-[11px] text-ink-faint">{{ file.name }}</p>
          <button class="btn-cta mt-3 w-full text-lg" :disabled="!file || analyzing" @click="analyze">
            {{ analyzing ? 'AI 解析中…' : '重新解析' }}
          </button>
          <p v-if="error" class="mt-2 text-xs text-red-700">{{ error }}</p>
          <p v-if="savedMessage" class="mt-2 text-xs text-sage">{{ savedMessage }}</p>
        </section>

        <section v-if="analysis" class="border border-warm-300 bg-paper p-4">
          <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">BACKGROUND</p>
          <h2 class="mt-1 font-display text-xl">模板背景</h2>
          <p class="mt-1 text-xs text-ink-faint">
            生成作品使用同色背景，并可叠加克制的纹理质感。
          </p>
          <div
            class="mt-3 h-20 border border-warm-300"
            :style="backgroundPreviewStyle"
          ></div>
          <div class="mt-3 flex items-center gap-2">
            <input
              class="h-10 w-14 cursor-pointer"
              type="color"
              :value="backgroundColor"
              @input="updateBackgroundColor(($event.target as HTMLInputElement).value)"
            />
            <span class="font-mono text-xs text-ink-soft">{{ backgroundColor }}</span>
            <button class="btn-rect ml-auto px-3 py-1 text-xs" @click="pickBackgroundColor">吸色</button>
          </div>
          <div class="mt-4 grid grid-cols-3 gap-2">
            <button
              v-for="texture in BACKGROUND_TEXTURES"
              :key="texture.id"
              type="button"
              class="border p-2 text-left text-[10px]"
              :class="backgroundTexture === texture.id ? 'border-ink bg-warm-100' : 'border-warm-300'"
              :title="texture.description"
              @click="updateBackgroundTexture(texture.id)"
            >
              <span
                class="mb-1 block h-8 w-full border border-black/5"
                :style="backgroundTextureStyle(backgroundColor, texture.id, backgroundTextureIntensity, backgroundTextureScale)"
              ></span>
              {{ texture.label }}
            </button>
          </div>
          <label class="mt-3 block text-xs text-ink-soft">
            纹理强度 {{ Math.round(backgroundTextureIntensity * 100) }}%
            <input
              class="mt-2 w-full"
              type="range"
              min="0"
              max="0.45"
              step="0.01"
              :value="backgroundTextureIntensity"
              @input="updateBackgroundTextureNumber('textureIntensity', ($event.target as HTMLInputElement).value)"
            />
          </label>
          <label class="mt-2 block text-xs text-ink-soft">
            纹理尺度 {{ backgroundTextureScale.toFixed(1) }}×
            <input
              class="mt-2 w-full"
              type="range"
              min="0.5"
              max="4"
              step="0.1"
              :value="backgroundTextureScale"
              @input="updateBackgroundTextureNumber('textureScale', ($event.target as HTMLInputElement).value)"
            />
          </label>
        </section>

        <section v-if="analysis" class="border border-warm-300 bg-paper p-4">
          <div class="flex items-center justify-between gap-2">
            <h2 class="font-display text-xl">图层</h2>
            <div class="flex items-center gap-1.5">
              <button
                class="btn-rect px-2 py-1 text-[10px] disabled:opacity-35"
                :disabled="!history.length"
                @click="undo"
              >撤销</button>
              <button
                class="btn-rect px-2 py-1 text-[10px] disabled:opacity-35"
                :disabled="!future.length"
                @click="redo"
              >重做</button>
              <button class="px-1 text-xs text-ink-faint" @click="layersOpen = !layersOpen">
                {{ layersOpen ? '收起' : '展开' }} · {{ orderedObservations.length }}
              </button>
            </div>
          </div>
          <template v-if="layersOpen">
            <p class="mt-1 text-[10px] text-ink-faint">拖动调整层级 · Ctrl+C / Ctrl+V 复制 · Delete 删除</p>
            <div class="mt-3 grid grid-cols-3 gap-2">
              <button
                class="btn-rect justify-center px-2 py-1 text-[11px]"
                @click="addObservation('text')"
              >+ 文字</button>
              <button
                class="btn-rect justify-center px-2 py-1 text-[11px]"
                @click="addObservation('image')"
              >+ 图片</button>
              <button
                class="btn-rect justify-center px-2 py-1 text-[11px]"
                @click="addObservation('shape')"
              >+ 色块</button>
            </div>
            <div class="mt-3 max-h-[420px] space-y-1 overflow-auto">
              <div
                v-for="(observation, index) in orderedObservations"
                :key="observation.id"
                draggable="true"
                role="button"
                tabindex="0"
                class="flex w-full cursor-grab items-center gap-1.5 border px-2 py-2 text-left text-xs active:cursor-grabbing"
                :class="[
                  selectedId === observation.id ? 'border-ink bg-warm-100' : 'border-warm-300',
                  dragOverLayerId === observation.id ? 'border-t-2 border-t-sage' : '',
                ]"
                @click="selectObservation(observation.id)"
                @keydown.enter="selectObservation(observation.id)"
                @dragstart="startLayerDrag($event, observation.id)"
                @dragover.prevent="dragOverLayerId = observation.id"
                @drop="dropLayer($event, observation.id)"
                @dragend="draggingLayerId = null; dragOverLayerId = null"
              >
                <span class="text-ink-faint">⋮⋮</span>
                <span class="min-w-0 flex-1 truncate">{{ roleLabel(observation.roleCandidate) }}</span>
                <span class="font-mono text-[9px] text-ink-faint">z{{ observation.zIndex }}</span>
                <button
                  type="button"
                  class="h-6 w-5 border border-current/20 text-[10px] disabled:opacity-25"
                  :disabled="index === 0"
                  title="上移一层"
                  @click.stop="moveObservation(observation.id, -1)"
                  @pointerdown.stop
                >↑</button>
                <button
                  type="button"
                  class="h-6 w-5 border border-current/20 text-[10px] disabled:opacity-25"
                  :disabled="index === orderedObservations.length - 1"
                  title="下移一层"
                  @click.stop="moveObservation(observation.id, 1)"
                  @pointerdown.stop
                >↓</button>
                <button
                  type="button"
                  class="shrink-0 border border-red-200 px-2 py-1 text-[10px] text-red-700 hover:border-red-500 hover:bg-red-50"
                  :aria-label="`删除${roleLabel(observation.roleCandidate)}图层`"
                  @click.stop="deleteObservation(observation.id)"
                  @pointerdown.stop
                >删除</button>
              </div>
            </div>
          </template>
          <label class="mt-4 block text-xs text-ink-soft">
            模板名称
            <input v-model="templateName" class="field-input mt-1" maxlength="40" />
          </label>
          <button class="btn-cta mt-3 w-full text-base" :disabled="compiling" @click="compileTemplate">
            {{ compiling ? '编译并保存中…' : '编译并保存模板' }}
          </button>
        </section>

        <section class="border border-warm-300 bg-paper p-4">
          <div class="flex items-center justify-between">
            <h2 class="font-display text-xl">模板库</h2>
            <span class="text-[10px] text-ink-faint">{{ savedTemplates.length }} 个</span>
          </div>
          <p v-if="!savedTemplates.length" class="mt-3 text-xs text-ink-faint">还没有保存模板</p>
          <div v-else class="mt-3 max-h-[300px] space-y-2 overflow-auto">
            <div
              v-for="item in savedTemplates"
              :key="item.templateId"
              class="relative min-h-[84px] pl-5"
            >
              <div
                class="pointer-events-none absolute left-0 top-1/2 z-10 w-14 -translate-y-1/2 -rotate-2 border-[3px] border-paper bg-warm-100 shadow-[0_5px_14px_rgba(43,39,35,0.2)]"
                aria-hidden="true"
              >
                <img
                  v-if="item.previewUrl"
                  :src="assetUrl(item.previewUrl)"
                  :alt="`${item.name}模板预览`"
                  class="aspect-[3/4] w-full bg-warm-100 object-contain"
                  draggable="false"
                />
                <span
                  v-else
                  class="flex aspect-[3/4] w-full items-center justify-center font-display text-base text-ink"
                  :style="{ background: item.backgroundColor || '#f5f5f5' }"
                >{{ item.name.slice(0, 1) }}</span>
              </div>
              <div class="h-full border border-warm-300 p-2 pl-11 transition-colors hover:border-ink">
                <template v-if="renamingTemplateId === item.templateId">
                  <input
                    v-model="renameDraft"
                    class="field-input"
                    maxlength="40"
                    autofocus
                    @keydown.enter.prevent="confirmRename(item)"
                    @keydown.escape="renamingTemplateId = ''"
                  />
                  <div class="mt-2 flex gap-2">
                    <button class="btn-rect px-2 py-1 text-[10px]" @click="confirmRename(item)">确定</button>
                    <button class="px-2 py-1 text-[10px] text-ink-faint" @click="renamingTemplateId = ''">取消</button>
                  </div>
                </template>
                <template v-else>
                  <button
                    class="block w-full truncate text-left text-sm"
                    @click="openSavedTemplate(item.templateId)"
                  >{{ item.name }}</button>
                  <div class="mt-2 flex flex-wrap gap-2">
                    <template v-if="!item.builtin">
                      <button
                        class="btn-rect px-2 py-1 text-[10px]"
                        @click="editSavedTemplate(item.templateId)"
                      >打开编辑</button>
                      <button
                        class="px-2 py-1 text-[10px] text-sage"
                        @click="beginRename(item)"
                      >重命名</button>
                      <button
                        class="border border-red-200 px-2 py-1 text-[10px] text-red-700 hover:border-red-500 hover:bg-red-50 disabled:opacity-40"
                        :disabled="deletingTemplateId === item.templateId"
                        @click="deleteSavedTemplate(item)"
                      >{{ deletingTemplateId === item.templateId ? '删除中…' : '删除' }}</button>
                    </template>
                    <span
                      v-else
                      class="border border-sage/40 bg-sage/10 px-2 py-1 text-[10px] text-sage"
                    >系统内置 · 只读</span>
                    <RouterLink
                      :to="{ path: '/studio', query: { template: item.templateId } }"
                      class="px-2 py-1 text-[10px] text-ink-soft"
                    >用于生成</RouterLink>
                  </div>
                </template>
                <span class="mt-1 block text-[10px] text-ink-faint">
                  {{ item.layerCount }} 图层 · {{ item.fieldCount }} 字段
                </span>
              </div>
            </div>
            <RouterLink
              v-if="template && savedTemplates.length"
              :to="{ path: '/studio', query: { template: template.templateId } }"
              class="btn-cta mt-3 flex w-full justify-center text-base"
            >
              使用此模板继续生成
            </RouterLink>
          </div>
        </section>
      </aside>

      <section class="min-w-0 space-y-4 xl:flex xl:h-full xl:min-h-0 xl:flex-col xl:overflow-hidden">
        <div
          v-if="previewUrl"
          ref="posterStageRef"
          class="overflow-auto border border-warm-300 bg-warm-100 p-3 xl:flex xl:min-h-0 xl:flex-1 xl:items-center xl:justify-center xl:overflow-hidden"
        >
          <div
            ref="posterRef"
            class="relative mx-auto max-w-[880px] select-none overflow-hidden"
            :style="posterFit ? { width: `${posterFit.width}px`, height: `${posterFit.height}px` } : undefined"
          >
            <img
              :src="previewUrl"
              alt="参考海报"
              class="block h-auto w-full"
              draggable="false"
              @load="onPosterImageLoad"
              @pointerdown="selectedId = null"
            />
            <div
              v-for="observation in analysis?.observations || []"
              :key="observation.id"
              class="absolute cursor-move border-2"
              :class="selectedId === observation.id
                ? 'border-ink bg-ink/10'
                : observation.reviewRequired
                  ? 'border-red-500 bg-red-500/10'
                  : 'border-sage bg-sage/10'"
              :style="{
                left: `${observation.bbox[0] * 100}%`,
                top: `${observation.bbox[1] * 100}%`,
                width: `${observation.bbox[2] * 100}%`,
                height: `${observation.bbox[3] * 100}%`,
                zIndex: selectedId === observation.id
                  ? 100000
                  : Number(observation.zIndex || 1),
                transform: `rotate(${observation.rotation || 0}deg)`,
                transformOrigin: 'center',
              }"
              @pointerdown="beginObservationInteraction($event, observation)"
            >
              <img
                v-if="observation.type === 'image' && observation.assetId"
                :src="assetUrl(observation.assetId)"
                alt=""
                class="pointer-events-none absolute max-w-none"
                :style="{
                  ...observationImageCropStyle(observation),
                  transform: `${observation.flipX ? 'scaleX(-1)' : ''} ${observation.flipY ? 'scaleY(-1)' : ''}`.trim() || undefined,
                  filter: observation.blur ? `blur(${Number(observation.blur)}px)` : undefined,
                }"
                draggable="false"
              />
              <span class="pointer-events-none absolute left-0 top-0 max-w-full truncate bg-ink px-1 py-0.5 text-[9px] text-paper">
                {{ roleLabel(observation.roleCandidate) }} · 识别置信度 {{ Math.round((observation.confidence || 0) * 100) }}%
              </span>
              <template v-if="selectedId === observation.id">
                <button
                  v-for="direction in resizeDirections"
                  :key="direction"
                  data-resize="true"
                  class="absolute h-3 w-3 rounded-full border border-ink bg-white"
                  :class="handleClasses[direction]"
                  :aria-label="`调整 ${direction}`"
                  @pointerdown.stop="startResize($event, observation, direction)"
                ></button>
                <span class="pointer-events-none absolute left-1/2 top-0 h-5 w-px -translate-x-1/2 -translate-y-full bg-ink"></span>
                <button
                  data-rotate="true"
                  class="absolute left-1/2 top-0 flex h-4 w-4 -translate-x-1/2 -translate-y-[calc(100%+1.25rem)] items-center justify-center rounded-full border border-ink bg-white text-[10px] cursor-grab active:cursor-grabbing"
                  aria-label="旋转框，按住 Shift 以 15 度吸附"
                  @pointerdown.stop="startRotate($event, observation)"
                >↻</button>
              </template>
            </div>
            <div
              v-for="(guide, index) in guides"
              :key="`${guide.axis}-${index}`"
              class="pointer-events-none absolute z-[99999] bg-sage/90"
              :style="guide.axis === 'x'
                ? { left: `${guide.position * 100}%`, top: 0, width: '1px', height: '100%' }
                : { left: 0, top: `${guide.position * 100}%`, width: '100%', height: '1px' }"
            ></div>
          </div>
        </div>
        <div v-else class="flex min-h-[520px] items-center justify-center border border-dashed border-warm-300 text-sm text-ink-faint xl:min-h-0 xl:flex-1">
          请选择一张参考海报
        </div>

        <div v-if="template" class="border border-sage bg-sage/5 p-4 xl:shrink-0">
          <p class="font-mono text-[10px] tracking-[0.16em] text-sage">TEMPLATE READY</p>
          <h2 class="mt-1 font-display text-2xl">{{ template.name }}</h2>
          <p class="mt-1 text-sm text-ink-soft">
            已完成结构化编译：{{ template.layers.length }} 个图层、{{ template.fields.length }} 个可填写字段。
          </p>
          <div class="mt-4 grid gap-3 md:grid-cols-2">
            <div class="border border-warm-300 bg-paper p-3">
              <p class="text-[10px] text-ink-faint">可填写内容</p>
              <p class="mt-1 text-sm">
                {{ template.fields.map((field) => String(field.label || field.key)).join('、') }}
              </p>
            </div>
            <div class="border border-warm-300 bg-paper p-3">
              <p class="text-[10px] text-ink-faint">画布尺寸</p>
              <p class="mt-1 font-mono text-sm">
                {{ template.canvas.width }} × {{ template.canvas.height }}
              </p>
            </div>
          </div>
          <p class="mt-3 text-xs text-ink-faint">
            模板已经保存到后端模板库；可继续打开编辑、重命名或直接用于商品生成。
          </p>
          <div class="mt-3 flex flex-wrap gap-2">
            <button
              v-if="!template.builtin"
              class="btn-rect px-3 py-1.5 text-xs"
              @click="editSavedTemplate(template.templateId)"
            >打开编辑此模板</button>
            <RouterLink
              :to="{ path: '/studio', query: { template: template.templateId } }"
              class="btn-cta px-3 py-1.5 text-xs"
            >用于生成</RouterLink>
          </div>
        </div>
      </section>

      <aside class="border border-warm-300 bg-paper p-4 xl:min-h-0 xl:overflow-y-auto xl:overscroll-contain xl:pr-2">
        <template v-if="selected">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <p class="font-mono text-[10px] tracking-[0.16em] text-ink-faint">SELECTED LAYER</p>
              <h2 class="mt-1 truncate font-display text-xl">{{ roleLabel(selected.roleCandidate) }}</h2>
            </div>
          </div>
          <div class="mt-4 border border-warm-300 bg-warm-100/50 p-3">
            <div class="flex items-center justify-between">
              <p class="font-display text-sm">重叠组分</p>
              <span class="font-mono text-[10px] text-ink-faint">{{ overlappingObservations.length }}</span>
            </div>
            <p v-if="!overlappingObservations.length" class="mt-2 text-[10px] text-ink-faint">
              当前框没有重叠对象
            </p>
            <div v-else class="mt-2 space-y-1">
              <button
                v-for="item in overlappingObservations"
                :key="item.id"
                class="flex w-full items-center gap-2 border border-warm-300 bg-paper px-2 py-1.5 text-left text-[11px] hover:border-ink"
                @click="selectObservation(item.id)"
              >
                <span class="min-w-0 flex-1 truncate">{{ roleLabel(item.roleCandidate) }}</span>
                <span class="font-mono text-[9px] text-ink-faint">z{{ item.zIndex }}</span>
              </button>
            </div>
          </div>
          <div class="mt-4 space-y-3">
            <label class="block text-xs text-ink-soft">
              元素类型
              <select class="field-input mt-1" :value="selected.type" @change="updateType(selected.id, ($event.target as HTMLSelectElement).value as PosterObservation['type'])">
                <option value="text">文字</option>
                <option value="image">图片</option>
                <option value="shape">形状</option>
              </select>
            </label>
            <label class="block text-xs text-ink-soft">
              语义角色
              <select class="field-input mt-1" :value="selected.roleCandidate" @change="updateRole(selected.id, ($event.target as HTMLSelectElement).value)">
                <option v-for="role in roleOptions" :key="role.value" :value="role.value">{{ role.label }}</option>
              </select>
            </label>
            <label v-if="selected.type === 'image'" class="btn-rect inline-flex cursor-pointer justify-center px-3 py-1.5 text-xs">
              {{ selected.assetId ? '替换图片素材' : '上传图片素材' }}
              <input class="hidden" type="file" accept="image/png,image/jpeg,image/webp" @change="uploadObservationImage" />
            </label>
            <div v-if="selected.type === 'image' && selected.assetId" class="flex gap-2">
              <button class="btn-rect flex-1 px-3 py-1.5 text-xs" @click="cropOpen = true">裁剪图片</button>
              <button v-if="selected.crop" class="px-2 py-1 text-xs text-ink-faint hover:text-ink" @click="restoreObservationImage">恢复完整图片</button>
            </div>
            <div v-if="selected.type === 'image'" class="grid grid-cols-3 gap-2">
              <label class="text-xs text-ink-soft">
                模糊
                <input
                  class="field-input mt-1"
                  type="number"
                  min="0"
                  :value="selected.blur || 0"
                  @change="updateObservation(selected.id, (item) => item.blur = Number(($event.target as HTMLInputElement).value))"
                />
              </label>
              <label class="flex items-center gap-2 pt-5 text-xs text-ink-soft">
                <input
                  type="checkbox"
                  :checked="!!selected.flipX"
                  @change="updateObservation(selected.id, (item) => item.flipX = ($event.target as HTMLInputElement).checked)"
                />
                水平翻转
              </label>
              <label class="flex items-center gap-2 pt-5 text-xs text-ink-soft">
                <input
                  type="checkbox"
                  :checked="!!selected.flipY"
                  @change="updateObservation(selected.id, (item) => item.flipY = ($event.target as HTMLInputElement).checked)"
                />
                垂直翻转
              </label>
            </div>
            <label v-if="selected.type === 'shape'" class="block text-xs text-ink-soft">
              色块颜色
              <input
                class="mt-1 h-9 w-full"
                type="color"
                :value="String(selected.style?.fill || selected.fill || productReferenceColor)"
                @input="updateColorBlockFill(selected.id, ($event.target as HTMLInputElement).value)"
              />
            </label>
            <div v-if="selected.type === 'shape'" class="grid grid-cols-2 gap-2">
              <label class="text-xs text-ink-soft">
                圆角
                <input
                  class="field-input mt-1"
                  type="number"
                  min="0"
                  :value="Number(selected.style?.radius || 0)"
                  @change="updateObservation(selected.id, (item) => item.style = { ...(item.style || {}), radius: Number(($event.target as HTMLInputElement).value) })"
                />
              </label>
              <label class="text-xs text-ink-soft">
                模糊
                <input
                  class="field-input mt-1"
                  type="number"
                  min="0"
                  :value="Number(selected.style?.blur || 0)"
                  @change="updateObservation(selected.id, (item) => item.style = { ...(item.style || {}), blur: Number(($event.target as HTMLInputElement).value) })"
                />
              </label>
            </div>
            <label
              v-if="['decoration', 'geometricPattern'].includes(String(selected.roleCandidate))"
              class="block text-xs text-ink-soft"
            >
              装饰主次
              <select
                class="field-input mt-1"
                :value="selected.importance || 'secondary'"
                @change="updateImportance(selected.id, ($event.target as HTMLSelectElement).value as 'primary' | 'secondary')"
              >
                <option value="primary">主装饰</option>
                <option value="secondary">次装饰</option>
              </select>
            </label>
            <label v-if="selected.type === 'text'" class="block text-xs text-ink-soft">
              文字内容
              <textarea
                class="field-textarea mt-1 min-h-20 border border-warm-300 p-2"
                :value="selected.text"
                @input="updateText(selected.id, ($event.target as HTMLTextAreaElement).value)"
              ></textarea>
            </label>
            <div class="grid grid-cols-2 gap-2">
              <label v-for="(label, index) in ['X', 'Y', '宽', '高']" :key="label" class="text-xs text-ink-soft">
                {{ label }} %
                <input
                  class="field-input mt-1"
                  type="number"
                  step="0.1"
                  :value="Math.round(selected.bbox[index] * 1000) / 10"
                  @change="updateBox(selected.id, index, ($event.target as HTMLInputElement).value)"
                />
              </label>
            </div>
            <div class="grid grid-cols-2 gap-2">
              <label class="text-xs text-ink-soft">
                zIndex
                <input class="field-input mt-1" type="number" :value="selected.zIndex" @change="updateNumber(selected.id, 'zIndex', ($event.target as HTMLInputElement).value)" />
              </label>
              <label class="text-xs text-ink-soft">
                旋转
                <input class="field-input mt-1" type="number" :value="selected.rotation || 0" @change="updateNumber(selected.id, 'rotation', ($event.target as HTMLInputElement).value)" />
              </label>
            </div>
            <label class="block text-xs text-ink-soft">
              透明度 {{ Math.round((selected.opacity ?? 1) * 100) }}%
              <input
                class="mt-2 w-full"
                type="range"
                min="0"
                max="1"
                step="0.01"
                :value="selected.opacity ?? 1"
                @input="updateNumber(selected.id, 'opacity', ($event.target as HTMLInputElement).value)"
              />
            </label>

            <template v-if="selected.type === 'text'">
              <div class="border-t border-warm-300 pt-3">
                <p class="font-display text-lg">文字样式</p>
                <p
                  v-if="selected.style?.fontSizeSource === 'estimated-from-bbox'
                    || selected.style?.fontSizeSource === 'vision-clamped-to-bbox'"
                  class="mt-2 text-[11px] leading-relaxed text-amber-700"
                >
                  当前字号已根据 JSON 框高校正；可在下方手动微调，生成时会优先沿用该字号。
                </p>
                <label class="mt-2 block text-xs text-ink-soft">
                  字体
                  <select class="field-input mt-1" :value="selectedFontId" @change="updateStyle(selected.id, 'fontId', ($event.target as HTMLSelectElement).value)">
                    <optgroup v-for="group in FONT_GROUPS" :key="group.id" :label="group.label">
                      <option v-for="font in group.fonts" :key="`${group.id}-${font.id}`" :value="font.id">
                        {{ font.label }} · {{ font.description }}
                      </option>
                    </optgroup>
                  </select>
                </label>
                <div class="mt-2 grid grid-cols-2 gap-2">
                  <label class="text-xs text-ink-soft">
                    字号
                    <input class="field-input mt-1" type="number" min="8" max="320" :value="selected.style?.fontSize || 40" @change="updateStyle(selected.id, 'fontSize', ($event.target as HTMLInputElement).value)" />
                  </label>
                  <label class="text-xs text-ink-soft">
                    字重
                    <select class="field-input mt-1" :value="selected.style?.fontWeight || 700" @change="updateStyle(selected.id, 'fontWeight', ($event.target as HTMLSelectElement).value)">
                      <option v-for="weight in [300, 400, 500, 600, 700, 800, 900]" :key="weight" :value="weight">{{ weight }}</option>
                    </select>
                  </label>
                </div>
                <div class="mt-2 grid grid-cols-2 gap-2">
                  <label class="text-xs text-ink-soft">
                    颜色
                    <input class="mt-1 h-9 w-full" type="color" :value="String(selected.style?.color || '#222222')" @input="updateStyle(selected.id, 'color', ($event.target as HTMLInputElement).value)" />
                  </label>
                  <label class="text-xs text-ink-soft">
                    对齐
                    <select class="field-input mt-1" :value="selected.style?.textAlign || 'left'" @change="updateStyle(selected.id, 'textAlign', ($event.target as HTMLSelectElement).value)">
                      <option value="left">左</option>
                      <option value="center">中</option>
                      <option value="right">右</option>
                    </select>
                  </label>
                </div>
                <label class="mt-2 block text-xs text-ink-soft">
                  文字方向
                  <select class="field-input mt-1" :value="String(selected.style?.writingMode || 'horizontal')" @change="updateStyle(selected.id, 'writingMode', ($event.target as HTMLSelectElement).value)">
                    <option value="horizontal">横排</option>
                    <option value="vertical">中文竖排</option>
                  </select>
                </label>
                <div class="mt-2 grid grid-cols-2 gap-2">
                  <label class="text-xs text-ink-soft">
                    行高
                    <input class="field-input mt-1" type="number" min="0" :value="Number(selected.style?.lineHeight || selected.style?.fontSize || 40)" @change="updateStyle(selected.id, 'lineHeight', ($event.target as HTMLInputElement).value)" />
                  </label>
                  <label class="text-xs text-ink-soft">
                    字间距
                    <input class="field-input mt-1" type="number" step="0.5" :value="Number(selected.style?.letterSpacing || 0)" @change="updateStyle(selected.id, 'letterSpacing', ($event.target as HTMLInputElement).value)" />
                  </label>
                </div>
                <label class="mt-2 block text-xs text-ink-soft">
                  垂直对齐
                  <select class="field-input mt-1" :value="String(selected.style?.verticalAlign || 'top')" @change="updateStyle(selected.id, 'verticalAlign', ($event.target as HTMLSelectElement).value)">
                    <option value="top">顶部</option>
                    <option value="middle">居中</option>
                    <option value="bottom">底部</option>
                  </select>
                </label>
              </div>
            </template>

            <button class="btn-rect w-full justify-center text-xs" @click="saveAnalysis">保存解析结果</button>
          </div>
        </template>
        <p v-else class="text-sm text-ink-faint">点击海报中的框或左侧图层进行编辑。</p>
      </aside>
    </main>
    <ImageCropDialog
      v-if="selected?.type === 'image' && selected.assetId"
      :open="cropOpen"
      :src="assetUrl(selected.assetId)"
      :crop="selected.crop"
      @close="cropOpen = false"
      @apply="applyObservationCrop"
    />
  </div>
</template>
