const DEFAULT_API_BASE = import.meta.env.DEV ? '' : window.location.origin
const API_BASE = (import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE).replace(/\/$/, '')

/** 一条文案：键名由风格配置决定，值是字符串或字符串数组。 */
export type CopyVariant = Record<string, string | string[]>

export interface StyleField {
  key: string
  label: string
  kind: 'text' | 'list'
  maxChars: number
  maxItems: number
  generated: boolean
}

export interface StyleSpec {
  key: string
  label: string
  fields: StyleField[]
}

/** 与文案块一一对应的修改意见；留空的条目保持原样。 */
export type CopyFeedback = Record<string, string | string[]>
export interface CopyAnalysis {
  category: string
  color: string
  visible_features: string[]
  scene: string[]
  confidence: number
  warning: string
  copywriting: CopyVariant[]
  source: 'ai' | 'local_fallback'
}
export interface PosterElement {
  id: string
  type: 'image' | 'text' | 'shape'
  role?: string
  sourceStrategy?: 'library' | 'generated' | 'procedural'
  selectionReason?: string
  src?: string
  content?: string
  /** Text before width-driven wrapping; used to reflow live while resizing. */
  sourceContent?: string
  autoReflow?: boolean
  shape?: 'rect' | 'tech-corner' | 'soft-shadow'
  fill?: string
  opacity?: number
  radius?: number
  blur?: number
  crop?: {
    x: number
    y: number
    width: number
    height: number
  }
  x: number
  y: number
  width: number
  height: number
  rotation?: number
  zIndex: number
  fontSize?: number
  preferredFontSize?: number
  referenceFontSize?: number
  fontSizeSource?: 'vision' | 'estimated-from-bbox' | 'vision-clamped-to-bbox' | 'template'
  preserveReferenceFontSize?: boolean
  fontSelection?: 'auto' | 'manual' | 'fallback'
  fontScope?: 'title' | 'body'
  fontWeight?: number
  fontFamily?: string
  letterSpacing?: number
  lineSpacings?: number[]
  lineAlignments?: Array<'left' | 'center' | 'right' | 'justify'>
  lineHeight?: number
  preferredLineHeight?: number
  preferredLetterSpacing?: number
  flipX?: boolean
  flipY?: boolean
  color?: string
  textAlign?: 'left' | 'center' | 'right'
  writingMode?: 'horizontal' | 'vertical'
  verticalAlign?: 'top' | 'middle' | 'bottom'
  textFit?: {
    fits: boolean
    width: number
    height: number
    boxWidth: number
    boxHeight: number
    fontSize: number
    lineHeight: number
  }
}
export interface PosterDocument {
  id: string
  name: string
  productName?: string
  templateId: string
  canvas: {
    width: number
    height: number
    backgroundImage?: string
    backgroundColor?: string
    backgroundTexture?: 'none' | 'paper' | 'linen' | 'concrete' | 'canvas' | 'grain'
    backgroundTextureIntensity?: number
    backgroundTextureScale?: number
  }
  elements: PosterElement[]
}
export interface PosterCandidate extends PosterDocument {
  previewUrl: string
  backgroundProvider: string
}
export interface GenerateResult {
  jobId: string
  input: Record<string, unknown>
  candidates: PosterCandidate[]
}

export interface GenerationJobEvent {
  key: string
  message: string
  status: 'running' | 'done' | 'failed'
  updatedAt: string
}

export interface GenerationJobStatus {
  jobId: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  events: GenerationJobEvent[]
  current: string
  result: { jobId: string; document: PosterDocument; previewUrl: string } | null
  error: string
}

export interface PosterObservation {
  id: string
  type: 'text' | 'image' | 'shape'
  role?: string
  roleCandidate?: string
  description?: string
  fill?: string
  importance?: 'primary' | 'secondary'
  text?: string
  bbox: [number, number, number, number]
  rotation?: number
  zIndex?: number
  opacity?: number
  confidence?: number
  assetId?: string
  crop?: {
    x: number
    y: number
    width: number
    height: number
  }
  blur?: number
  flipX?: boolean
  flipY?: boolean
  reviewRequired?: boolean
  style?: Record<string, unknown>
  field?: Record<string, unknown>
  constraints?: Record<string, unknown>
}

export interface PosterAnalysis {
  schemaVersion?: number
  analysisId?: string
  imageId?: string
  analysisMeta?: {
    layerPriorityVersion?: number
    layerOrderCustomized?: boolean
    [key: string]: unknown
  }
  canvas: { width: number; height: number }
  style?: Record<string, unknown>
  background?: Record<string, unknown>
  observations: PosterObservation[]
  sourceUrl?: string
  generationPrompt?: string
}

export interface PosterTemplate {
  schemaVersion: number
  templateId: string
  name: string
  builtin?: boolean
  canvas: { width: number; height: number }
  style: Record<string, unknown>
  background: Record<string, unknown>
  generationPrompt?: string
  decorations?: Array<Record<string, unknown>>
  fields: Array<Record<string, unknown>>
  layers: Array<Record<string, unknown>>
  constraints: Array<Record<string, unknown>>
  source?: Record<string, unknown>
}

export interface PosterTemplateSummary {
  templateId: string
  name: string
  builtin?: boolean
  canvas: { width: number; height: number }
  fieldCount: number
  layerCount: number
  previewUrl?: string
  backgroundColor?: string
  backgroundTexture?: string
  backgroundTextureIntensity?: number
  backgroundTextureScale?: number
  createdAt?: string
  updatedAt?: string
  generationPrompt?: string
}

async function parseResponse<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    throw Object.assign(new Error(payload?.detail || `请求失败（HTTP ${response.status}）`), {
      status: response.status,
    })
  }
  return payload as T
}

export function assetUrl(path: string | null | undefined): string {
  if (!path) return ''
  if (/^(https?:|data:|blob:)/.test(path)) return path
  return `${API_BASE}${path.startsWith('/') ? '' : '/'}${path}`
}

let assetSessionRequest: Promise<void> | undefined

function ensureAssetSession(): Promise<void> {
  assetSessionRequest ??= fetch(`${API_BASE}/api/asset-session`, {
    signal: AbortSignal.timeout(15_000),
    method: 'POST',
    credentials: 'include',
  }).then((response) => {
    if (!response.ok) throw new Error('无法初始化素材会话。')
  }).catch((error: unknown) => {
    assetSessionRequest = undefined
    throw error
  })
  return assetSessionRequest
}

export async function uploadEditorAsset(file: File) {
  await ensureAssetSession()
  const body = new FormData()
  body.append('image', file)
  return parseResponse<{ url: string; width: number; height: number }>(
    await fetch(`${API_BASE}/api/editor-assets`, {
      method: 'POST',
      credentials: 'include',
      body,
    }),
  )
}

export async function renderEditorBackground(input: {
  width: number
  height: number
  color: string
  texture: 'none' | 'paper' | 'linen' | 'concrete' | 'canvas' | 'grain'
  intensity: number
  scale: number
  token?: string
}) {
  await ensureAssetSession()
  return parseResponse<{ url: string }>(
    await fetch(`${API_BASE}/api/editor/background-texture`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
  )
}

export async function cutoutProduct(file: File, signal?: AbortSignal) {
  await ensureAssetSession()
  const body = new FormData()
  body.append('image', file)
  return parseResponse<{
    jobId: string
    imageName: string
    cutoutUrl: string
    editorCutoutUrl?: string
  }>(
    await fetch(`${API_BASE}/api/cutout`, { method: 'POST', credentials: 'include', body, signal })
  )
}

export async function refineCutout(input: {
  jobId: string
  keepMask: Blob
  eraseMask: Blob
}) {
  const body = new FormData()
  body.append('keep_mask', input.keepMask, 'keep-mask.png')
  body.append('erase_mask', input.eraseMask, 'erase-mask.png')
  return parseResponse<{
    jobId: string
    cutoutUrl: string
    editorCutoutUrl?: string
    productFeatures: Record<string, unknown>
    manual: boolean
  }>(
    await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(input.jobId)}/refine-cutout`, {
      signal: AbortSignal.timeout(60_000),
      credentials: 'include',
      method: 'POST',
      body,
    }),
  )
}

export async function analyzeCopy(file: File): Promise<CopyAnalysis> {
  const body = new FormData()
  body.append('image', file)
  return parseResponse<CopyAnalysis>(
    await fetch(`${API_BASE}/api/analyze-copy`, { method: 'POST', body })
  )
}

export async function fetchStyleSpecs(): Promise<Record<string, StyleSpec>> {
  const payload = await parseResponse<{ styles: StyleSpec[] }>(
    await fetch(`${API_BASE}/api/styles`)
  )
  return Object.fromEntries(payload.styles.map((item) => [item.key, item]))
}

export async function compilePosterTemplate(
  analysis: PosterAnalysis,
  options?: { templateId?: string; name?: string },
): Promise<PosterTemplate> {
  return parseResponse<PosterTemplate>(
    await fetch(`${API_BASE}/api/templates/compile`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        analysis,
        templateId: options?.templateId,
        name: options?.name,
      }),
    }),
  )
}

export async function analyzeReferencePoster(file: File): Promise<PosterAnalysis> {
  await ensureAssetSession()
  const body = new FormData()
  body.append('image', file)
  return parseResponse<PosterAnalysis>(
    await fetch(`${API_BASE}/api/templates/analyze-reference`, {
      credentials: 'include',
      method: 'POST',
      body,
    }),
  )
}

export async function savePosterTemplate(template: PosterTemplate): Promise<PosterTemplate> {
  return parseResponse<PosterTemplate>(
    await fetch(`${API_BASE}/api/templates`, {
      credentials: 'include',
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ template }),
    }),
  )
}

export async function listPosterTemplates(): Promise<PosterTemplateSummary[]> {
  const payload = await parseResponse<{ templates: PosterTemplateSummary[] }>(
    await fetch(`${API_BASE}/api/templates`),
  )
  return payload.templates
}

export async function fetchPosterTemplate(templateId: string): Promise<PosterTemplate> {
  return parseResponse<PosterTemplate>(
    await fetch(`${API_BASE}/api/templates/${encodeURIComponent(templateId)}`),
  )
}

export async function updatePosterTemplate(
  templateId: string,
  template: PosterTemplate,
): Promise<PosterTemplate> {
  return parseResponse<PosterTemplate>(
    await fetch(`${API_BASE}/api/templates/${encodeURIComponent(templateId)}`, {
      credentials: 'include',
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ template }),
    }),
  )
}

export async function deletePosterTemplate(
  templateId: string,
): Promise<{ ok: boolean; templateId: string }> {
  return parseResponse<{ ok: boolean; templateId: string }>(
    await fetch(`${API_BASE}/api/templates/${encodeURIComponent(templateId)}`, {
      credentials: 'include',
      method: 'DELETE',
    }),
  )
}

export async function generateFromPosterTemplate(input: {
  templateId: string
  image: File
  uploadJobId?: string
  content: Record<string, string | string[]>
}): Promise<{ jobId: string; document: PosterDocument; previewUrl: string }> {
  await ensureAssetSession()
  const body = new FormData()
  body.append('image', input.image)
  if (input.uploadJobId) body.append('uploadJobId', input.uploadJobId)
  body.append('content', JSON.stringify(input.content))
  return parseResponse<{ jobId: string; document: PosterDocument; previewUrl: string }>(
    await fetch(`${API_BASE}/api/templates/${encodeURIComponent(input.templateId)}/generate`, {
      credentials: 'include',
      method: 'POST',
      body,
    }),
  )
}

export async function startPosterTemplateGeneration(input: {
  templateId: string
  image: File
  uploadJobId?: string
  content: Record<string, string | string[]>
}): Promise<{ jobId: string; async: true; statusUrl: string }> {
  await ensureAssetSession()
  const body = new FormData()
  body.append('image', input.image)
  if (input.uploadJobId) body.append('uploadJobId', input.uploadJobId)
  body.append('content', JSON.stringify(input.content))
  return parseResponse(
    await fetch(
      `${API_BASE}/api/templates/${encodeURIComponent(input.templateId)}/generate-async`,
      { method: 'POST', credentials: 'include', body },
    ),
  )
}

export async function fetchGenerationJob(jobId: string, signal?: AbortSignal): Promise<GenerationJobStatus> {
  return parseResponse<GenerationJobStatus>(
    await fetch(`${API_BASE}/api/generation-jobs/${encodeURIComponent(jobId)}`, {
      signal,
      cache: 'no-store',
      credentials: 'include',
    }),
  )
}

export async function generateTemplateCopy(input: {
  templateId: string
  jobId: string
  context: CopyVariant
}): Promise<{ jobId: string; copywriting: CopyVariant[]; warning: string }> {
  const body = new FormData()
  body.append('jobId', input.jobId)
  body.append('context', JSON.stringify(input.context))
  return parseResponse<{ jobId: string; copywriting: CopyVariant[]; warning: string }>(
    await fetch(`${API_BASE}/api/templates/${encodeURIComponent(input.templateId)}/copy`, {
      credentials: 'include',
      method: 'POST',
      body,
    }),
  )
}

export async function refineTemplateCopy(input: {
  templateId: string
  jobId: string
  current: CopyVariant
  feedback: CopyFeedback
}): Promise<{ jobId: string; copywriting: CopyVariant[]; warning: string }> {
  return parseResponse<{ jobId: string; copywriting: CopyVariant[]; warning: string }>(
    await fetch(`${API_BASE}/api/templates/${encodeURIComponent(input.templateId)}/copy/refine`, {
      credentials: 'include',
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
  )
}

export async function instantiatePosterTemplate(input: {
  template: PosterTemplate
  content: Record<string, string | string[]>
  productUrl: string
  backgroundUrl?: string
  productSize?: [number, number]
  documentId?: string
}): Promise<PosterDocument> {
  return parseResponse<PosterDocument>(
    await fetch(`${API_BASE}/api/templates/instantiate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
  )
}

export async function generateCopy(input: {
  jobId: string
  style: string
  context: CopyVariant
}): Promise<CopyAnalysis & { jobId: string }> {
  const body = new FormData()
  body.append('jobId', input.jobId)
  body.append('style', input.style)
  body.append('context', JSON.stringify(input.context))
  return parseResponse<CopyAnalysis & { jobId: string }>(
    await fetch(`${API_BASE}/api/copy`, { method: 'POST', credentials: 'include', body })
  )
}

export async function translateProductName(text: string): Promise<string> {
  const result = await parseResponse<{ translation: string }>(
    await fetch(`${API_BASE}/api/translate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }),
  )
  return result.translation
}

export async function refineCopy(input: {
  jobId: string
  style: string
  current: CopyVariant
  feedback: CopyFeedback
}): Promise<CopyAnalysis & { jobId: string }> {
  return parseResponse<CopyAnalysis & { jobId: string }>(
    await fetch(`${API_BASE}/api/copy/refine`, {
      credentials: 'include',
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        jobId: input.jobId,
        style: input.style,
        current: input.current,
        feedback: input.feedback,
      }),
    })
  )
}

export async function generatePosters(input: {
  image: File
  uploadJobId?: string
  style: string
  copy: CopyVariant
}): Promise<GenerateResult> {
  await ensureAssetSession()
  const body = new FormData()
  body.append('image', input.image)
  if (input.uploadJobId) body.append('uploadJobId', input.uploadJobId)
  body.append('style', input.style)
  body.append('copy', JSON.stringify(input.copy))
  return parseResponse<GenerateResult>(
    await fetch(`${API_BASE}/api/generate`, { method: 'POST', credentials: 'include', body })
  )
}

export async function renderPoster(document: PosterDocument): Promise<Blob> {
  const response = await fetch(`${API_BASE}/api/render`, {
    credentials: 'include',
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(document),
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    throw new Error(payload?.detail || `导出失败（HTTP ${response.status}）`)
  }
  return response.blob()
}
