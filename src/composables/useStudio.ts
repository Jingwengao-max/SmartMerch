import { computed, reactive, ref } from 'vue'
import {
  assetUrl,
  cutoutProduct,
  fetchPosterTemplate,
  fetchStyleSpecs,
  generateCopy,
  generatePosters,
  generateTemplateCopy,
  fetchGenerationJob,
  listPosterTemplates,
  refineCopy,
  refineCutout,
  refineTemplateCopy,
  startPosterTemplateGeneration,
  translateProductName,
  type CopyFeedback,
  type CopyVariant,
  type GenerationJobEvent,
  type PosterCandidate,
  type PosterDocument,
  type StyleField,
  type StyleSpec,
  type PosterTemplate,
  type PosterTemplateSummary,
} from '@/services/posterApi'
import { readCutoutPreview } from '@/services/cutoutPreview'
import type { WorkDetail } from '@/services/worksApi'
import editorialPreview from '@/assets/images/works/showcase-2-magazine.png'
import simplePreview from '@/assets/images/works/showcase-4-minimal.jpg'
import comicPreview from '@/assets/images/works/showcase-3-retro.png'
import literaryPreview from '@/assets/images/works/showcase-5-literary.jpg'
import texturePreview from '@/assets/images/works/showcase-7-texture.png'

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
  preview?: string
}

export const styles: Style[] = [
  {
    key: 'editorial', name: '杂志', en: 'Editorial',
    desc: '暖纸底色、超大标题与手作感装饰',
    available: true, bg: '#faf5ed', fg: '#2b2723', preview: editorialPreview,
  },
  {
    key: 'style2', name: '简约', en: 'Simple',
    desc: '清晰留白、重点突出、信息层级简洁',
    available: true, bg: '#f5f5f5', fg: '#2b2723', preview: simplePreview,
  },
  {
    key: 'retro', name: '漫画', en: 'Comic',
    desc: '夸张标题、斜切构图与手绘轮廓感',
    available: true, bg: '#f7f0df', fg: '#6f2416', preview: comicPreview,
  },
  {
    key: 'literary', name: '文艺', en: 'Literary',
    desc: '高留白、纸感扫描与诗性微编辑',
    available: true, bg: '#f1eadb', fg: '#303030', preview: literaryPreview,
  },
  {
    key: 'collage', name: '质感', en: 'Texture',
    desc: '原色商品、专色纸块与撕纸构图',
    available: true, bg: '#f4f0e6', fg: '#2574d8', preview: texturePreview,
  },
]

export const genSteps = ['识别商品主体', '寻找视觉方向', '生成场景', '完成排版']
const PENDING_GENERATION_KEY = 'smartmerch.pendingGenerationJob'

const pendingGeneration = ref(readPendingGeneration())

function rememberPendingGeneration(jobId: string) {
  pendingGeneration.value = jobId
  try {
    window.sessionStorage.setItem(PENDING_GENERATION_KEY, jobId)
  } catch {
    // Session storage may be unavailable in private browsing modes.
  }
}

function readPendingGeneration() {
  try {
    return window.sessionStorage.getItem(PENDING_GENERATION_KEY) || ''
  } catch {
    return ''
  }
}

function clearPendingGeneration() {
  pendingGeneration.value = ''
  try {
    window.sessionStorage.removeItem(PENDING_GENERATION_KEY)
  } catch {
    // Ignore storage errors.
  }
}

const state = reactive({
  sourceFile: null as File | null,
  image: null as string | null,
  originalImage: '',
  imageName: '',
  cutoutUrl: '',
  editorCutoutUrl: '',
  uploadJobId: '',
  cutoutFile: null as File | null,
  cutoutManuallyRefined: false,
  jobId: '',
  removing: false,
  cutoutProgress: '',
  refiningCutout: false,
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
  generationEvents: [] as GenerationJobEvent[],
  genStep: -1,
  generated: false,
  candidates: [] as PosterCandidate[],
  editorDocument: null as PosterDocument | null,
  selectedCandidateIndex: 0,
  error: '',
  editingWorkId: null as string | null,
  editGeneration: 0,
  docVersion: 0,
  candidateDocVersion: 0,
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
      en: state.dynamicTemplate.builtin ? 'Built-in Template' : 'My Template',
      desc: state.dynamicTemplate.builtin
        ? '系统内置模板（只读）'
        : '从参考海报编译的动态模板',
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
  if (step.value === 0) return !!(state.sourceFile || state.cutoutUrl) && state.bgRemoved && !state.removing
  if (step.value === 1) return !!selectedStyle.value
  if (step.value === 2) return hasCopy.value
  return false
})

let activeCutout: AbortController | undefined

function releaseProduct() {
  activeCutout?.abort()
  activeCutout = undefined
  for (const url of new Set([state.image, state.originalImage])) {
    if (url?.startsWith('blob:')) URL.revokeObjectURL(url)
  }
}

function replacePreview(preview: string) {
  const previous = state.image
  state.image = preview
  if (previous?.startsWith('blob:') && previous !== state.originalImage) {
    URL.revokeObjectURL(previous)
  }
}

function onPreviewError(event: Event) {
  const image = event.target as HTMLImageElement
  if (image.getAttribute('src') !== state.image || !state.bgRemoved) return
  state.bgRemoved = false
  state.cutoutUrl = ''
  state.editorCutoutUrl = ''
  state.cutoutFile = null
  state.error = state.sourceFile ? '抠图预览加载失败，请重试。' : '抠图已失效，请重新上传商品。'
  replacePreview(state.originalImage)
}

async function setFile(file: File) {
  if (!file?.type.startsWith('image/')) return
  if ((state.image || state.generated || state.generating || pendingGeneration.value) &&
      !window.confirm('更换商品会清除当前海报和未保存的编辑，确定继续吗？')) return
  step.value = 0
  clearPendingGeneration()
  releaseProduct()
  // 替换商品图 = 开始新创作：断开与旧作品的关联。
  state.editingWorkId = null
  state.editGeneration++
  const original = URL.createObjectURL(file)
  Object.assign(state, {
    editorDocument: null,
    sourceFile: file,
    image: original,
    originalImage: original,
    imageName: file.name,
    cutoutUrl: '',
    editorCutoutUrl: '',
    uploadJobId: '',
    jobId: '',
    refiningCutout: false,
    generating: false,
    cutoutFile: null,
    cutoutManuallyRefined: false,
    bgRemoved: false,
    removing: true,
    analyzing: false,
    translating: false,
    refiningIndex: -1,
    copywriting: [],
    generated: false,
    candidates: [],
    error: '',
    aiWarning: '',
  })

  await runCutout(file)
}

async function retryCutout() {
  if (state.removing || state.bgRemoved || !state.sourceFile) return
  await runCutout(state.sourceFile)
}

async function runCutout(file: File) {
  const controller = new AbortController()
  activeCutout = controller
  const current = () => activeCutout === controller
  state.removing = true
  state.error = ''
  state.cutoutProgress = '正在上传并识别商品主体…'
  const timeout = AbortSignal.timeout(90_000)
  const signal = AbortSignal.any([controller.signal, timeout])
  const slow = window.setTimeout(() => {
    if (current()) state.cutoutProgress = '处理时间较长，正在等待服务器返回结果…'
  }, 12_000)
  try {
    const result = await cutoutProduct(file, signal)
    if (!current()) return
    window.clearTimeout(slow)
    if (!result?.jobId || !result.cutoutUrl) throw new Error('未收到有效的抠图结果。')
    const url = assetUrl(result.cutoutUrl)
    state.cutoutProgress = '正在读取透明商品图…'
    const { blob, preview } = await readCutoutPreview(url, signal, () => {
      if (current()) state.cutoutProgress = '读取失败，正在重试…'
    })
    if (!current()) {
      URL.revokeObjectURL(preview)
      return
    }
    const name = file.name.replace(/\.[^.]+$/, '') || 'product'
    state.cutoutFile = new File([blob], `${name}-cutout.png`, { type: 'image/png' })
    state.jobId = state.uploadJobId = result.jobId
    state.cutoutUrl = url
    state.editorCutoutUrl = assetUrl(result.editorCutoutUrl || result.cutoutUrl)
    replacePreview(preview)
    state.bgRemoved = true
  } catch (error) {
    if (!current()) return
    state.bgRemoved = false
    replacePreview(state.originalImage)
    if (timeout.aborted || (error instanceof DOMException && error.name === 'TimeoutError')) {
      state.error = '等待抠图超时，原图已保留，请稍后重试。'
    } else if (error instanceof TypeError) {
      state.error = '网络连接中断，请检查网络后重试。'
    } else {
      state.error = error instanceof Error ? error.message : '自动抠图失败，请重试。'
    }
  } finally {
    window.clearTimeout(slow)
    if (current()) {
      activeCutout = undefined
      state.removing = false
      state.cutoutProgress = ''
    }
  }
}

async function applyManualCutout(keepMask: Blob, eraseMask: Blob) {
  if (!state.uploadJobId || state.refiningCutout) return
  const generation = state.editGeneration
  const isCurrent = () => state.editGeneration === generation
  state.refiningCutout = true
  state.error = ''
  try {
    const result = await refineCutout({
      jobId: state.uploadJobId,
      keepMask,
      eraseMask,
    })
    if (!isCurrent()) return
    const { blob, preview } = await readCutoutPreview(assetUrl(result.cutoutUrl), AbortSignal.timeout(45_000))
    if (!isCurrent()) {
      URL.revokeObjectURL(preview)
      return
    }
    const safeName = state.imageName.replace(/\.[^.]+$/, '') || 'product'
    state.cutoutFile = new File([blob], `${safeName}-manual.png`, {
      type: 'image/png',
    })
    state.cutoutUrl = `${assetUrl(result.cutoutUrl)}?v=${Date.now()}`
    state.editorCutoutUrl = `${assetUrl(
      result.editorCutoutUrl || result.cutoutUrl,
    )}?v=${Date.now()}`
    replacePreview(preview)
    state.cutoutManuallyRefined = true
    state.bgRemoved = true
  } catch (error) {
    if (!isCurrent()) return
    state.error = error instanceof Error ? error.message : '手动抠图失败。'
    throw error
  } finally {
    if (isCurrent()) state.refiningCutout = false
  }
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

let styleRevision = 0

function invalidateCopyRequests() {
  styleRevision++
  state.copywriting = []
  state.analyzing = false
  state.translating = false
  state.refiningIndex = -1
  state.aiWarning = ''
}

function copyRequestGuard() {
  const generation = state.editGeneration
  const revision = styleRevision
  return () => generation === state.editGeneration && revision === styleRevision
}

function selectStyle(key: string) {
  const target = styles.find((item) => item.key === key)
  if (!target?.available || state.style === key) return
  if (state.style) {
    state.copyByStyle[state.style] = { ...state.copy }
  }
  state.style = key
  state.dynamicTemplate = null
  state.fields = state.styleSpecs[key]?.fields ?? []
  state.copy = { ...(state.copyByStyle[key] ?? {}) }
  invalidateCopyRequests()
}

async function selectDynamicTemplate(templateId: string) {
  if (!templateId || state.loadingTemplateDetail || state.dynamicTemplate?.templateId === templateId) return
  const isCurrent = copyRequestGuard()
  state.loadingTemplateDetail = true
  state.error = ''
  try {
    const template = await fetchPosterTemplate(templateId)
    if (!isCurrent()) return
    invalidateCopyRequests()
    if (state.style && state.style !== `dynamic:${template.templateId}`) {
      state.copyByStyle[state.style] = { ...state.copy }
    }
    state.dynamicTemplate = template
    state.style = `dynamic:${template.templateId}`
    state.fields = template.fields
      .filter((field) => field.type !== 'image')
      .map((field) => {
        const key = String(field.key)
        const isList = field.type === 'list'
        return {
          key,
          label: String(field.label || key),
          kind: isList ? 'list' : 'text',
          maxChars: Number(field.maxChars || 60),
          maxItems: Number(field.maxItems || 1),
          generated: false,
        } as StyleField
      })
    const cached = state.copyByStyle[state.style]
    state.copy = Object.fromEntries(state.fields.map((field) => {
      const value = cached?.[field.key]
      if (field.kind === 'list') {
        return [field.key, Array.from({ length: field.maxItems }, (_, index) =>
          Array.isArray(value) ? value[index] ?? '' : '')]
      }
      return [field.key, typeof value === 'string' ? value : '']
    })) as CopyVariant
    state.copyByStyle[state.style] = { ...state.copy }
    state.copywriting = []
    state.aiWarning = ''
  } catch (error) {
    if (!isCurrent()) return
    invalidateCopyRequests()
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
  if (!state.uploadJobId || state.analyzing || !state.style) return
  const isCurrent = copyRequestGuard()
  state.analyzing = true
  state.error = ''
  try {
    const result = state.dynamicTemplate
      ? await generateTemplateCopy({
          jobId: state.uploadJobId,
          templateId: state.dynamicTemplate.templateId,
          context: { ...state.copy },
        })
      : await generateCopy({
          jobId: state.uploadJobId,
          style: state.style,
          context: { ...state.copy },
        })
    if (!isCurrent()) return
    state.copywriting = result.copywriting
    state.aiWarning = result.warning
  } catch (error) {
    if (!isCurrent()) return
    state.aiWarning = error instanceof Error ? error.message : '文案生成失败。'
  } finally {
    if (isCurrent()) state.analyzing = false
  }
}

async function translateName() {
  const chineseName = String(state.copy.subtitle || '').trim()
  if (!chineseName || state.translating) return
  const isCurrent = copyRequestGuard()
  state.translating = true
  state.aiWarning = ''
  try {
    const title = await translateProductName(chineseName)
    if (isCurrent()) state.copy.title = title
  } catch (error) {
    if (!isCurrent()) return
    state.aiWarning = error instanceof Error ? error.message : '英文名生成失败，请稍后重试。'
  } finally {
    if (isCurrent()) state.translating = false
  }
}

async function refineCopywriting(index: number, feedback: CopyFeedback) {
  const current = state.copywriting[index]
  const hasFeedback = Object.values(feedback).some((value) => (
    Array.isArray(value) ? value.some((item) => item.trim()) : String(value ?? '').trim()
  ))
  if (!state.uploadJobId || !current || !hasFeedback || state.refiningIndex >= 0 || !state.style) return
  const isCurrent = copyRequestGuard()
  state.refiningIndex = index
  state.error = ''
  try {
    const result = state.dynamicTemplate
      ? await refineTemplateCopy({
          jobId: state.uploadJobId,
          templateId: state.dynamicTemplate.templateId,
          current,
          feedback,
        })
      : await refineCopy({
          jobId: state.uploadJobId, style: state.style, current, feedback,
        })
    if (!isCurrent()) return
    const refined = result.copywriting[0]
    if (refined) state.copywriting[index] = refined
    state.aiWarning = result.warning
  } catch (error) {
    if (!isCurrent()) return
    state.error = error instanceof Error ? error.message : '按意见修改失败。'
  } finally {
    if (isCurrent()) state.refiningIndex = -1
  }
}
function selectCandidate(index: number) {
  if (index !== state.selectedCandidateIndex && index >= 0 && index < state.candidates.length) {
    state.selectedCandidateIndex = index
    state.editorDocument = JSON.parse(JSON.stringify(state.candidates[index])) as PosterDocument
    state.candidateDocVersion = ++state.docVersion
  }
}
function updateEditorDocument(document: PosterDocument) {
  if (JSON.stringify(state.editorDocument) === JSON.stringify(document)) return
  state.editorDocument = document
  state.docVersion++
}

function applyDynamicGenerationResult(result: {
  jobId: string
  document: PosterDocument
  previewUrl: string
}) {
  state.jobId = result.jobId
  state.candidates = [{
    ...result.document,
    previewUrl: assetUrl(result.previewUrl),
    backgroundProvider: 'template-instantiator',
  }]
  state.selectedCandidateIndex = 0
  state.editorDocument = JSON.parse(JSON.stringify(result.document)) as PosterDocument
  state.candidateDocVersion = ++state.docVersion
  state.generated = true
  state.genStep = genSteps.length - 1
}

async function waitForDynamicGeneration(jobId: string, generation: number) {
  const deadline = Date.now() + 15 * 60_000
  let failures = 0
  while (state.editGeneration === generation) {
    const remaining = deadline - Date.now()
    if (remaining <= 0) throw new Error('等待生成超时，可继续查询原任务。')
    const signal = AbortSignal.timeout(Math.min(30_000, remaining))
    let job
    try {
      job = await fetchGenerationJob(jobId, signal)
    } catch (error) {
      if (state.editGeneration !== generation) return
      const status = (error as { status?: number })?.status
      if (status && status >= 400 && status < 500 && ![408, 425, 429].includes(status)) {
        clearPendingGeneration()
        throw error
      }
      // Retry only the status request. The server may still be rendering the poster.
      if (++failures > 5) throw new Error('暂时无法获取进度，已保留任务，请稍后继续查询。')
      state.error = '连接中断，正在重试查询生成进度…'
      const delay = Math.min(1000 * 2 ** (failures - 1), 10_000, deadline - Date.now())
      await new Promise((resolve) => window.setTimeout(resolve, delay))
      continue
    }
    if (state.editGeneration !== generation) return
    failures = 0
    state.error = ''
    state.generationEvents = job.events
    state.jobId = jobId
    if (job.status === 'failed') {
      clearPendingGeneration()
      throw new Error(job.error || '模板生成失败。')
    }
    if (job.status !== 'completed' || !job.result) {
      if (Date.now() >= deadline) throw new Error('等待生成超时，可继续查询原任务。')
      await new Promise((resolve) => window.setTimeout(resolve, 650))
      continue
    }
    applyDynamicGenerationResult(job.result)
    clearPendingGeneration()
    return
  }
}

// Files and blob URLs cannot survive a reload. Reuse the session-protected cutout.
const canRegenerate = computed(() => Boolean(
  (state.cutoutFile || state.sourceFile || state.cutoutUrl) && state.style && hasCopy.value
))

async function fetchRestoredCutout(): Promise<File> {
  const url = new URL(state.cutoutUrl, window.location.href)
  const assetOrigin = new URL(assetUrl('/generated/'), window.location.href)
  if (url.origin !== assetOrigin.origin || !url.pathname.startsWith(assetOrigin.pathname)) {
    throw new Error('商品图片地址无效，请重新上传。')
  }
  const response = await fetch(url, { credentials: 'include', cache: 'no-store' })
  if (!response.ok) throw new Error('商品图片已失效，请重新上传。')
  const blob = await response.blob()
  if (blob.type !== 'image/png') throw new Error('无法读取商品抠图，请重新上传。')
  return new File([blob], 'restored-cutout.png', { type: 'image/png' })
}

async function startGenerate() {
  if (pendingGeneration.value) return resumePendingGeneration()
  if (state.generating) return
  if (!canRegenerate.value || !state.style) {
    state.error = '缺少商品图或文案，请返回上传步骤并补充信息。'
    return
  }
  const generation = state.editGeneration
  const isCurrent = () => state.editGeneration === generation
  const previousResult = state.generated
  state.generating = true
  state.generated = false
  state.genStep = 0
  state.error = ''
  const progress = window.setInterval(() => {
    if (isCurrent() && state.genStep < genSteps.length - 1) state.genStep++
  }, 900)
  try {
    const generationImage = state.cutoutFile ?? state.sourceFile ?? await fetchRestoredCutout()
    if (!isCurrent()) return
    if (state.dynamicTemplate) {
      window.clearInterval(progress)
      state.generationEvents = []
      const started = await startPosterTemplateGeneration({
        templateId: state.dynamicTemplate.templateId,
        image: generationImage,
        uploadJobId: state.uploadJobId,
        content: { ...state.copy },
      })
      if (!isCurrent()) return
      state.jobId = started.jobId
      rememberPendingGeneration(started.jobId)
      await waitForDynamicGeneration(started.jobId, generation)
      return
    }
    const result = await generatePosters({
      image: generationImage,
      uploadJobId: state.uploadJobId,
      style: state.style,
      copy: { ...state.copy },
    })
    if (!isCurrent()) return
    state.jobId = result.jobId
    state.candidates = result.candidates.map((item) => ({ ...item, previewUrl: assetUrl(item.previewUrl) }))
    state.selectedCandidateIndex = 0
    state.editorDocument = state.candidates[0]
      ? JSON.parse(JSON.stringify(state.candidates[0])) as PosterDocument
      : null
    state.candidateDocVersion = ++state.docVersion
    state.generated = true
    state.genStep = genSteps.length - 1
  } catch (error) {
    if (!isCurrent()) return
    if (!pendingGeneration.value) state.generated = previousResult
    state.error = error instanceof Error ? error.message : '生成失败，请稍后重试。'
  } finally {
    window.clearInterval(progress)
    if (isCurrent()) state.generating = false
  }
}

async function resumePendingGeneration(): Promise<boolean> {
  if (state.generating) return true
  const jobId = pendingGeneration.value
  if (!jobId) return false
  const generation = state.editGeneration
  state.generating = true
  state.generated = false
  state.error = ''
  state.generationEvents = []
  state.jobId = jobId
  step.value = 3
  try {
    await waitForDynamicGeneration(jobId, generation)
    return true
  } catch (error) {
    if (state.editGeneration !== generation) return true
    state.error = error instanceof Error ? error.message : '恢复生成任务失败。'
    if (!pendingGeneration.value && state.editorDocument) state.generated = true
    else if (!state.sourceFile && !state.cutoutUrl && !pendingGeneration.value) step.value = 0
    // Keep the recovery error visible instead of resetting it on mount.
    return true
  } finally {
    if (state.editGeneration === generation) state.generating = false
  }
}

function reset() {
  clearPendingGeneration()
  releaseProduct()
  state.editingWorkId = null
  state.editGeneration++
  Object.assign(state, {
    sourceFile: null, image: null, originalImage: '', imageName: '', cutoutUrl: '',
    editorCutoutUrl: '',
    uploadJobId: '',
    cutoutFile: null, cutoutManuallyRefined: false, jobId: '', removing: false,
    refiningCutout: false,
    bgRemoved: false, analyzing: false, translating: false, refiningIndex: -1,
    style: null, fields: [], copy: {}, copyByStyle: {}, copywriting: [],
    dynamicTemplate: null,
    aiWarning: '', generating: false, generationEvents: [], genStep: -1, generated: false,
    candidates: [], editorDocument: null, selectedCandidateIndex: 0, error: '',
  })
  step.value = 0
  loadStyleSpecs()
  loadDynamicTemplates()
}

// ── 打开已保存作品 ─────────────────────────────────────────
let pendingOpenWork: WorkDetail | null = null
let resumeStudio = false

function preserveStudio() {
  resumeStudio = true
}

function consumeStudioResume() {
  const shouldResume = resumeStudio
  resumeStudio = false
  return shouldResume
}

function setPendingOpenWork(detail: WorkDetail) {
  pendingOpenWork = detail
}

function consumePendingOpenWork(): WorkDetail | null {
  const detail = pendingOpenWork
  pendingOpenWork = null
  return detail
}

async function loadSavedWork(detail: WorkDetail) {
  releaseProduct()
  clearPendingGeneration()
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
  state.originalImage = ''
  state.imageName = ''
  state.cutoutUrl = ''
  state.editorCutoutUrl = ''
  state.uploadJobId = ''
  state.cutoutFile = null
  state.cutoutManuallyRefined = false
  state.jobId = ''
  state.removing = false
  state.refiningCutout = false
  state.bgRemoved = false
  state.generating = false
  state.genStep = -1
  state.copywriting = []
  state.analyzing = false
  state.translating = false
  state.refiningIndex = -1
  state.aiWarning = ''
  state.error = ''
  state.candidateDocVersion = ++state.docVersion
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
    steps, genSteps, state, step, selectedCandidate, canRegenerate, canNext, previewTitle, hasCopy,
    styles, selectedStyle, selectStyle,
    dynamicTemplates: computed(() => state.dynamicTemplates),
    loadingTemplates: computed(() => state.loadingTemplates),
    loadingTemplateDetail: computed(() => state.loadingTemplateDetail),
    isDynamicTemplate, selectDynamicTemplate, loadDynamicTemplates, loadStyleSpecs,
    setFile, retryCutout, onPreviewError, next, back, goTo, applyCopywriting, generateCopySuggestions, translateName,
    applyManualCutout,
    refineCopywriting, selectCandidate, textValue, setText, listValue, setList,
    updateEditorDocument, pendingGeneration, startGenerate, resumePendingGeneration, reset,
    loadSavedWork, setPendingOpenWork, consumePendingOpenWork,
    preserveStudio, consumeStudioResume,
  }
}
