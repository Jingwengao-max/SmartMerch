import { computed, ref, watch } from 'vue'
import { useAuth } from './useAuth'
import { useStudio } from './useStudio'
import { useWorks } from './useWorks'

const auth = useAuth()
const works = useWorks()
const studio = useStudio()
const { state, step, pendingGeneration } = studio
const ready = ref(false)
const draft = ref<'none' | 'saved' | 'failed'>('none')
const key = computed(() => 'smartmerch.studio.v1.' + (auth.state.user?.id ?? 'guest'))

// Keep the editable document and generation inputs, never File objects or blob URLs.
function snapshot() {
  return {
    step: step.value,
    pending: pendingGeneration.value,
    style: state.style,
    dynamicTemplate: state.dynamicTemplate,
    fields: state.fields,
    copy: state.copy,
    copyByStyle: state.copyByStyle,
    uploadJobId: state.uploadJobId,
    imageName: state.imageName,
    cutoutUrl: state.cutoutUrl,
    editorCutoutUrl: state.editorCutoutUrl,
    cutoutManuallyRefined: state.cutoutManuallyRefined,
    editingWorkId: state.editingWorkId,
    document: state.editorDocument,
    preview: studio.selectedCandidate.value?.previewUrl ?? '',
  }
}

const needsDraft = computed(() => Boolean(pendingGeneration.value ||
  (state.editorDocument ? works.isDirty.value : state.bgRemoved || studio.hasCopy.value)))

function persist() {
  if (!ready.value || auth.state.status === 'initializing') return
  try {
    if (!needsDraft.value) {
      draft.value = 'none'
      window.sessionStorage.removeItem(key.value)
      return
    }
    window.sessionStorage.setItem(key.value, JSON.stringify(snapshot()))
    draft.value = 'saved'
  } catch {
    if (needsDraft.value) draft.value = 'failed'
  }
}

// Batch synchronous updates (e.g. applying a candidate) into a single storage write.
watch([() => state.docVersion, () => state.editGeneration, () => state.copy,
  () => state.cutoutUrl, () => state.style, () => state.editingWorkId,
  step, pendingGeneration, needsDraft, () => works.state.savedVersion], persist, { deep: true })

watch(key, (next, previous) => {
  if (!ready.value) return
  if (previous.endsWith('.guest')) {
    // A guest can sign in to save the current poster.
    persist()
    if (draft.value !== 'failed') {
      try { window.sessionStorage.removeItem(previous) } catch { /* storage unavailable */ }
    }
  } else if (previous !== next) {
    // Never transfer a signed-in user's work to a different account.
    ready.value = false
    studio.reset()
    draft.value = 'none'
    ready.value = true
  }
})

function initializeDraft(restore: boolean, requestedTemplate?: string) {
  ready.value = true
  if (!restore) return false
  try {
    const raw = window.sessionStorage.getItem(key.value)
    if (!raw) return false
    const data: ReturnType<typeof snapshot> = JSON.parse(raw)
    if (requestedTemplate && !data.pending && data.dynamicTemplate?.templateId !== requestedTemplate) return false
    if (data.pending !== pendingGeneration.value || !Number.isInteger(data.step) ||
        data.step < 0 || data.step > 3 || !data.copy || !Array.isArray(data.fields) ||
        (data.document && (!data.document.canvas || !Array.isArray(data.document.elements)))) return false
    const doc = data.document
    Object.assign(state, {
      style: data.style, dynamicTemplate: data.dynamicTemplate, fields: data.fields,
      copy: data.copy, copyByStyle: data.copyByStyle, uploadJobId: data.uploadJobId,
      cutoutUrl: data.cutoutUrl, editorCutoutUrl: data.editorCutoutUrl,
      imageName: data.imageName, image: data.cutoutUrl || null, bgRemoved: !!data.cutoutUrl,
      cutoutManuallyRefined: data.cutoutManuallyRefined,
      sourceFile: null, cutoutFile: null, originalImage: '', error: '',
      editingWorkId: data.editingWorkId, editorDocument: doc, generated: !!doc,
      candidates: doc ? [{ ...doc, previewUrl: data.preview, backgroundProvider: 'draft' }] : [],
      selectedCandidateIndex: 0,
    })
    state.docVersion++
    works.state.savedVersion = null
    step.value = doc ? 3 : data.step
    draft.value = 'saved'
    void studio.loadStyleSpecs().catch(() => {})
    void studio.loadDynamicTemplates()
    return true
  } catch {
    return false
  }
}

const saveStatus = computed(() => {
  if (works.state.saving) return '保存中…'
  if (state.editorDocument && !works.isDirty.value) return '已保存到我的作品'
  if (draft.value === 'failed') return '本地草稿保存失败'
  if (draft.value === 'saved') return '已保存本标签页草稿'
  return '未保存'
})

export function useStudioDraft() {
  return { initializeDraft, persist, needsDraft, saveStatus }
}
