import { computed, reactive, ref } from 'vue'
import {
  assetUrl,
  cutoutProduct,
  fetchPosterTemplate,
  fetchStyleSpecs,
  generateCopy,
  generateFromPosterTemplate,
  generatePosters,
  generateTemplateCopy,
  listPosterTemplates,
  refineCopy,
  refineTemplateCopy,
  translateProductName,
  type CopyFeedback,
  type CopyVariant,
  type PosterCandidate,
  type PosterDocument,
  type StyleField,
  type StyleSpec,
  type PosterTemplate,
  type PosterTemplateSummary,
} from '@/services/posterApi'
import type { WorkDetail } from '@/services/worksApi'

export const steps = [
  { no: '01', key: 'upload', title: '上传商品', en: 'Upload' },
  { no: '02', key: 'style', title: '设计风格', en: 'Style' },
  { no: '03', key: 'copy', title: '确认文案', en: 'Copy' },
  { no: '04', key: 'generate', title: '生成作品', en: 'Generate' },
]

export interface Style {
  key: string
  name: string
  en: string
  desc: string
  /** 目前只有学习版式可用，其余风格尚未导入。 */
  available: boolean
  bg: string
  fg: string
}

export const styles: Style[] = [
  {
    key: 'editorial', name: '杂志', en: 'Editorial',
    desc: '暖纸底色、超大标题与手作感装饰',
    available: true, bg: '#faf5ed', fg: '#2b2723',
  },
  { key: 'natural', name: '自然', en: 'Natural', desc: '清新、有机、贴近自然', available: false, bg: '#7b8a72', fg: '#f6f3ec' },
  {
    key: 'style2', name: '简约', en: 'Simple',
    desc: '清晰留白、重点突出、信息层级简洁',
    available: true, bg: '#f5f5f5', fg: '#2b2723',
  },
  {
    key: 'retro', name: '复古', en: 'Retro',
    desc: '复古杂志排版、斜切构图与商品轮廓纹样',
    available: true, bg: '#f7f0df', fg: '#6f2416',
  },
  {
    key: 'literary', name: '文艺', en: 'Literary',
    desc: '高留白、纸感扫描与诗性微编辑',
    available: true, bg: '#f1eadb', fg: '#303030',
  },
  { key: 'festive', name: '节日', en: 'Festive', desc: '喜庆、热闹、有氛围', available: false, bg: '#c08b62', fg: '#fff8ee' },
]

export const genSteps = ['识别商品主体', '寻找视觉方向', '生成场景', '完成排版']

const state = reactive({
  sourceFile: null as File | null,
  image: null as string | null,
  imageName: '',
  cutoutUrl: '',
  jobId: '',
  removing: false,
  bgRemoved: false,
  analyzing: false,
  translating: false,
  refiningIndex: -1,
  style: null as string | null,
  styleSpecs: {} as Record<string, StyleSpec>,
  dynamicTemplates: [] as PosterTemplateSummary[],
  dynamicTemplate: null as PosterTemplate | null,
  loadingTemplates: false,
  loadingTemplateDetail: false,
  fields: [] as StyleField[],
  copy: {} as CopyVariant,
  copyByStyle: {} as Record<string, CopyVariant>,
  copywriting: [] as CopyVariant[],
  aiWarning: '',
  generating: false,
  genStep: -1,
  generated: false,
  candidates: [] as PosterCandidate[],
  editorDocument: null as PosterDocument | null,
  selectedCandidateIndex: 0,
  error: '',
  editingWorkId: null as string | null,
  editGeneration: 0,
  docVersion: 0,
})

const step = ref(0)
const selectedStyle = computed<Style | null>(() => {
  if (state.dynamicTemplate) {
    const palette = Array.isArray(state.dynamicTemplate.style.palette)
      ? state.dynamicTemplate.style.palette.map(String)
      : []
    const background = state.dynamicTemplate.background || {}
    return {
      key: `dynamic:${state.dynamicTemplate.templateId}`,
      name: state.dynamicTemplate.name,
      en: 'My Template',
      desc: '从参考海报编译的动态模板',
      available: true,
      bg: String(background.color || palette[0] || '#f5f5f5'),
      fg: palette[2] || palette[1] || '#2b2723',
    }
  }
  return styles.find((item) => item.key === state.style) ?? null
})
const isDynamicTemplate = computed(() => !!state.dynamicTemplate)
const hasCopy = computed(() => Object.values(state.copy).some((value) => (
  Array.isArray(value) ? value.some((item) => item.trim()) : String(value ?? '').trim()
)))
const previewTitle = computed(() => {
  const source = state.copy.title || state.copy.name || state.copy.subtitle || ''
  return String(source)
})
const selectedCandidate = computed<PosterCandidate | null>(() => state.candidates[state.selectedCandidateIndex] ?? null)
const canNext = computed(() => {
  if (step.value === 0) return !!state.sourceFile && state.bgRemoved && !state.removing
  if (step.value === 1) return !!selectedStyle.value
  if (step.value === 2) return hasCopy.value
  return false
})

async function setFile(file: File) {
  if (!file?.type.startsWith('image/')) return
  if (state.image?.startsWith('blob:')) URL.revokeObjectURL(state.image)
  // 替换商品图 = 开始新创作：断开与旧作品的关联。
  state.editingWorkId = null
  state.editGeneration++
  Object.assign(state, {
    sourceFile: file,
    image: URL.createObjectURL(file),
    imageName: file.name,
    cutoutUrl: '',
    bgRemoved: false,
    removing: true,
    analyzing: false,
    refiningIndex: -1,
    copywriting: [],
    generated: false,
    candidates: [],
    error: '',
    aiWarning: '',
  })

  const cutoutTask = cutoutProduct(file)
    .then(async (result) => {
      state.jobId = result.jobId
      state.cutoutUrl = assetUrl(result.cutoutUrl)
      state.image = state.cutoutUrl
      state.bgRemoved = true
    })
    .catch((error: Error) => {
      state.error = error.message
      state.bgRemoved = false
    })
    .finally(() => (state.removing = false))

  await cutoutTask
}

function next() { if (canNext.value && step.value < 3) step.value++ }
function back() { if (step.value > 0 && !state.generating) step.value-- }
function goTo(index: number) { if (index >= 0 && index <= step.value && !state.generating) step.value = index }

let specsPromise: Promise<void> | null = null
async function loadStyleSpecs() {
  if (specsPromise) return specsPromise
  specsPromise = (async () => {
    try {
      state.styleSpecs = await fetchStyleSpecs()
    } catch (error) {
      specsPromise = null
      throw error
    }
  })()
  return specsPromise
}

async function loadDynamicTemplates() {
  if (state.loadingTemplates) return
  state.loadingTemplates = true
  try {
    state.dynamicTemplates = await listPosterTemplates()
  } catch {
    state.dynamicTemplates = []
  } finally {
    state.loadingTemplates = false
  }
}

function selectStyle(key: string) {
  const target = styles.find((item) => item.key === key)
  if (!target?.available) return
  if (state.style && state.style !== key) {
    state.copyByStyle[state.style] = { ...state.copy }
  }
  state.style = key
  state.dynamicTemplate = null
  state.fields = state.styleSpecs[key]?.fields ?? []
  state.copy = { ...(state.copyByStyle[key] ?? {}) }
  state.copywriting = []
  state.aiWarning = ''
}

async function selectDynamicTemplate(templateId: string) {
  if (!templateId || state.loadingTemplateDetail) return
  state.loadingTemplateDetail = true
  state.error = ''
  try {
    const template = await fetchPosterTemplate(templateId)
    if (state.style && state.style !== `dynamic:${template.templateId}`) {
      state.copyByStyle[state.style] = { ...state.copy }
    }
    state.dynamicTemplate = template
    state.style = `dynamic:${template.templateId}`
    state.fields = template.fields
      .filter((field) => field.type !== 'image')
      .map((field) => {
        const key = String(field.key)
        const layers = template.layers.filter(
          (layer) => String(layer.bindTo || '') === key,
        )
        const defaults = layers
          .map((layer) => String(layer.defaultText || ''))
          .filter(Boolean)
        const isList = field.type === 'list'
        return {
          key,
          label: String(field.label || key),
          kind: isList ? 'list' : 'text',
          maxChars: Number(field.maxChars || 60),
          maxItems: Number(field.maxItems || Math.max(1, defaults.length)),
          generated: false,
        } as StyleField
      })
    state.copy = Object.fromEntries(state.fields.map((field) => {
      const layers = template.layers.filter(
        (layer) => String(layer.bindTo || '') === field.key,
      )
      const defaults = layers
        .map((layer) => String(layer.defaultText || ''))
        .filter(Boolean)
      return [field.key, field.kind === 'list' ? defaults : defaults[0] || '']
    })) as CopyVariant
    state.copyByStyle[state.style] = { ...state.copy }
    state.copywriting = []
    state.aiWarning = ''
  } catch (error) {
    state.error = error instanceof Error ? error.message : '动态模板加载失败。'
    state.dynamicTemplate = null
    state.style = null
    state.fields = []
  } finally {
    state.loadingTemplateDetail = false
  }
}

function textValue(key: string): string {
  const value = state.copy[key]
  return typeof value === 'string' ? value : ''
}

function setText(key: string, value: string) {
  state.copy[key] = value
}

function listValue(key: string, index: number): string {
  const value = state.copy[key]
  return Array.isArray(value) ? value[index] ?? '' : ''
}

function setList(key: string, index: number, value: string) {
  const current = state.copy[key]
  const list = Array.isArray(current) ? [...current] : []
  while (list.length <= index) list.push('')
  list[index] = value
  state.copy[key] = list
}

function applyCopywriting(option: CopyVariant) {
  const next: CopyVariant = { ...state.copy }
  for (const [key, value] of Object.entries(option)) {
    next[key] = Array.isArray(value) ? [...value] : String(value)
  }
  state.copy = next
}

async function generateCopySuggestions() {
  if (!state.jobId || state.analyzing || !state.style) return
  state.analyzing = true
  state.error = ''
  try {
    const result = state.dynamicTemplate
      ? await generateTemplateCopy({
          jobId: state.jobId,
          templateId: state.dynamicTemplate.templateId,
          context: { ...state.copy },
        })
      : await generateCopy({
          jobId: state.jobId,
          style: state.style,
          context: { ...state.copy },
        })
    state.copywriting = result.copywriting
    state.aiWarning = result.warning
  } catch (error) {
    state.aiWarning = error instanceof Error ? error.message : '文案生成失败。'
  } finally {
    state.analyzing = false
  }
}

async function translateName() {
  const chineseName = String(state.copy.subtitle || '').trim()
  if (!chineseName || state.translating) return
  state.translating = true
  state.aiWarning = ''
  try {
    state.copy.title = await translateProductName(chineseName)
  } catch (error) {
    state.aiWarning = error instanceof Error ? error.message : '英文名生成失败，请稍后重试。'
  } finally {
    state.translating = false
  }
}

async function refineCopywriting(index: number, feedback: CopyFeedback) {
  const current = state.copywriting[index]
  const hasFeedback = Object.values(feedback).some((value) => (
    Array.isArray(value) ? value.some((item) => item.trim()) : String(value ?? '').trim()
  ))
  if (!current || !hasFeedback || state.refiningIndex >= 0 || !state.style) return
  state.refiningIndex = index
  state.error = ''
  try {
    const result = state.dynamicTemplate
      ? await refineTemplateCopy({
          jobId: state.jobId,
          templateId: state.dynamicTemplate.templateId,
          current,
          feedback,
        })
      : await refineCopy({
          jobId: state.jobId, style: state.style, current, feedback,
        })
    const refined = result.copywriting[0]
    if (refined) state.copywriting[index] = refined
    state.aiWarning = result.warning
  } catch (error) {
    state.error = error instanceof Error ? error.message : '按意见修改失败。'
  } finally {
    state.refiningIndex = -1
  }
}
function selectCandidate(index: number) {
  if (index >= 0 && index < state.candidates.length) {
    state.selectedCandidateIndex = index
    state.editorDocument = JSON.parse(JSON.stringify(state.candidates[index])) as PosterDocument
    state.docVersion++
  }
}
function updateEditorDocument(document: PosterDocument) {
  state.editorDocument = document
  state.docVersion++
}

async function startGenerate() {
  if (state.generating || !state.sourceFile || !state.style || !hasCopy.value) return
  state.generating = true
  state.generated = false
  state.genStep = 0
  state.error = ''
  const progress = window.setInterval(() => {
    if (state.genStep < genSteps.length - 1) state.genStep++
  }, 900)
  try {
    if (state.dynamicTemplate) {
      const result = await generateFromPosterTemplate({
        templateId: state.dynamicTemplate.templateId,
        image: state.sourceFile,
        content: { ...state.copy },
      })
      state.jobId = result.jobId
      state.candidates = [{
        ...result.document,
        previewUrl: assetUrl(result.previewUrl),
        backgroundProvider: 'template-instantiator',
      }]
      state.selectedCandidateIndex = 0
      state.editorDocument = JSON.parse(JSON.stringify(result.document)) as PosterDocument
      state.generated = true
      state.genStep = genSteps.length - 1
      return
    }
    const result = await generatePosters({
      image: state.sourceFile,
      style: state.style,
      copy: { ...state.copy },
    })
    state.jobId = result.jobId
    state.candidates = result.candidates.map((item) => ({ ...item, previewUrl: assetUrl(item.previewUrl) }))
    state.selectedCandidateIndex = 0
    state.editorDocument = state.candidates[0]
      ? JSON.parse(JSON.stringify(state.candidates[0])) as PosterDocument
      : null
    state.docVersion++
    state.generated = true
    state.genStep = genSteps.length - 1
  } catch (error) {
    state.error = error instanceof Error ? error.message : '生成失败，请稍后重试。'
  } finally {
    window.clearInterval(progress)
    state.generating = false
  }
}

function reset() {
  if (state.image?.startsWith('blob:')) URL.revokeObjectURL(state.image)
  state.editingWorkId = null
  state.editGeneration++
  Object.assign(state, {
    sourceFile: null, image: null, imageName: '', cutoutUrl: '', jobId: '', removing: false,
    bgRemoved: false, analyzing: false, translating: false, refiningIndex: -1,
    style: null, fields: [], copy: {}, copyByStyle: {}, copywriting: [],
    dynamicTemplate: null,
    aiWarning: '', generating: false, genStep: -1, generated: false,
    candidates: [], editorDocument: null, selectedCandidateIndex: 0, error: '',
  })
  step.value = 0
  loadStyleSpecs()
  loadDynamicTemplates()
}

// ── 打开已保存作品 ─────────────────────────────────────────
let pendingOpenWork: WorkDetail | null = null

function setPendingOpenWork(detail: WorkDetail) {
  pendingOpenWork = detail
}

function consumePendingOpenWork(): WorkDetail | null {
  const detail = pendingOpenWork
  pendingOpenWork = null
  return detail
}

async function loadSavedWork(detail: WorkDetail) {
  state.editGeneration++
  state.editingWorkId = detail.id
  const document = JSON.parse(JSON.stringify(detail.document)) as PosterDocument
  state.editorDocument = document
  state.generated = true
  state.candidates = [{
    ...document,
    previewUrl: assetUrl(detail.previewUrl),
    backgroundProvider: 'works',
  }]
  state.selectedCandidateIndex = 0
  state.style = detail.meta?.style ?? null
  state.copy = JSON.parse(JSON.stringify(detail.meta?.copy ?? {}))
  state.sourceFile = null
  state.image = null
  state.imageName = ''
  state.cutoutUrl = ''
  state.jobId = ''
  state.removing = false
  state.bgRemoved = false
  state.generating = false
  state.genStep = -1
  state.copywriting = []
  state.aiWarning = ''
  state.error = ''
  state.docVersion++
  step.value = 3
  try {
    await loadStyleSpecs()
    state.fields = state.style ? state.styleSpecs[state.style]?.fields ?? [] : []
  } catch {
    state.fields = []
  }
}

export function useStudio() {
  return {
    steps, genSteps, state, step, selectedCandidate, canNext, previewTitle, hasCopy,
    styles, selectedStyle, selectStyle,
    dynamicTemplates: computed(() => state.dynamicTemplates),
    loadingTemplates: computed(() => state.loadingTemplates),
    loadingTemplateDetail: computed(() => state.loadingTemplateDetail),
    isDynamicTemplate, selectDynamicTemplate, loadDynamicTemplates,
    setFile, next, back, goTo, applyCopywriting, generateCopySuggestions, translateName,
    refineCopywriting, selectCandidate, textValue, setText, listValue, setList,
    updateEditorDocument, startGenerate, reset,
    loadSavedWork, setPendingOpenWork, consumePendingOpenWork,
  }
}
