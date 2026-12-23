import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { resolve } from 'node:path'
import { createServer } from 'vite'

const api = {}
const storage = new Map()
globalThis.window = {
  setInterval, clearInterval, setTimeout, clearTimeout, confirm: () => true,
  location: { href: 'https://studio.example/studio', origin: 'https://studio.example' },
  sessionStorage: {
    setItem: (key, value) => storage.set(key, value),
    getItem: key => storage.get(key),
    removeItem: key => storage.delete(key),
  },
}
globalThis.Image = class {
  async decode() {}
}
globalThis.studioApi = api
const server = await createServer({
  configFile: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  resolve: { alias: { '@': resolve('src') } },
  plugins: [{
    name: 'studio-test',
    enforce: 'pre',
    load(id) {
      if (id.endsWith('/services/posterApi.ts')) {
        return ['fetchStyleSpecs', 'listPosterTemplates', 'fetchPosterTemplate', 'assetUrl', 'cutoutProduct', 'refineCutout', 'generateTemplateCopy', 'refineTemplateCopy', 'generateCopy', 'fetchGenerationJob',
          'startPosterTemplateGeneration', 'translateProductName', 'refineCopy']
          .map(name => 'export const ' + name + ' = (...args) => globalThis.studioApi.' + name + '(...args)')
          .join('\n')
      }
    },
  }],
})
after(() => server.close())
const { useStudio } = await server.ssrLoadModule('/src/composables/useStudio.ts')
const studio = useStudio()
const { state } = studio
const file = name => new File([name], name, { type: 'image/png' })
api.fetchStyleSpecs = async () => ({})
api.listPosterTemplates = async () => []
api.assetUrl = name => name
api.cutoutProduct = async image => ({ jobId: image.name, cutoutUrl: image.name })

test('a late download cannot overwrite the next product', async () => {
  const gate = Promise.withResolvers()
  const downloading = Promise.withResolvers()
  globalThis.fetch = async name => ({ ok: true, blob: async () => {
    if (name === 'A') {
      downloading.resolve()
      await gate.promise
    }
    return new Blob([name], { type: 'image/png' })
  } })
  const first = studio.setFile(file('A'))
  await downloading.promise
  await studio.setFile(file('B'))
  gate.resolve()
  await first
  assert.equal(await state.cutoutFile.text(), 'B')
})

test('late generation cannot restore a previous session', async () => {
  const gate = Promise.withResolvers()
  api.startPosterTemplateGeneration = () => gate.promise
  Object.assign(state, { sourceFile: file('A'), dynamicTemplate: { templateId: 'x' },
    style: 'dynamic:x', copy: { title: 'example' } })
  const pending = studio.startGenerate()
  await studio.setFile(file('B'))
  gate.resolve({ jobId: 'old' })
  await pending
  assert.equal(state.jobId, 'B')
  assert.equal(storage.size, 0)
})

test('switching away and back invalidates old copy, refinement and translation', async () => {
  const gate = Promise.withResolvers()
  api.generateCopy = api.refineCopy = api.translateProductName = () => gate.promise
  studio.selectStyle('editorial')
  state.uploadJobId = 'B'
  state.copy = { subtitle: 'name' }
  state.copywriting = [{ title: 'original' }]
  const pending = [studio.generateCopySuggestions(), studio.translateName(),
    studio.refineCopywriting(0, { title: 'shorter' })]
  studio.selectStyle('retro')
  studio.selectStyle('editorial')
  gate.resolve({ copywriting: [{ title: 'stale' }], warning: 'stale' })
  await Promise.all(pending)
  assert.deepEqual(state.copywriting, [])
  assert.equal(state.copy.title, undefined)
  assert.equal(state.aiWarning, '')
})

test('polling pauses at the deadline and keeps the job until a terminal response', async t => {
  const now = Date.now()
  t.mock.method(Date, 'now', () => now)
  api.startPosterTemplateGeneration = async () => ({ jobId: 'slow' })
  api.fetchGenerationJob = async () => {
    Date.now.mock.mockImplementation(() => now + 16 * 60_000)
    return { status: 'running', events: [] }
  }
  Object.assign(state, { sourceFile: file('A'), dynamicTemplate: { templateId: 'x' },
    style: 'dynamic:x', copy: { title: 'example' } })
  await studio.startGenerate()
  assert.match(state.error, /超时/)
  assert.equal(state.generating, false)
  assert.deepEqual([...storage.values()], ['slow'])
  api.fetchGenerationJob = async () => ({ status: 'failed', events: [], error: 'failed' })
  await studio.resumePendingGeneration()
  assert.equal(storage.size, 0)
  assert.equal(state.error, 'failed')
})

function prepareGeneration() {
  Object.assign(state, { sourceFile: file('A'), dynamicTemplate: { templateId: 'x' },
    style: 'dynamic:x', copy: { title: 'example' }, uploadJobId: 'upload' })
  api.startPosterTemplateGeneration = async () => ({ jobId: 'poster' })
}

const completed = {
  status: 'completed', events: [],
  result: { jobId: 'poster', document: { title: 'done' }, previewUrl: 'poster.png' },
}

test('cutout and copy operations still reference the original upload after generation', async () => {
  prepareGeneration()
  api.fetchGenerationJob = async () => completed
  await studio.startGenerate()
  const ids = []
  api.refineCutout = async input => {
    ids.push(input.jobId)
    return { cutoutUrl: 'refined' }
  }
  globalThis.fetch = async () => ({ ok: true, blob: async () => new Blob(['refined'], { type: 'image/png' }) })
  api.generateTemplateCopy = api.refineTemplateCopy = async input => {
    ids.push(input.jobId)
    return { copywriting: [{ title: 'new' }], warning: '' }
  }
  await studio.applyManualCutout(new Blob(), new Blob())
  await studio.generateCopySuggestions()
  await studio.refineCopywriting(0, { title: 'shorter' })
  assert.deepEqual(ids, ['upload', 'upload', 'upload'])
  assert.equal(state.jobId, 'poster')
})

test('network and 503 errors retry only the status GET', async t => {
  prepareGeneration()
  const start = t.mock.method(api, 'startPosterTemplateGeneration')
  const delays = []
  t.mock.method(window, 'setTimeout', (resolve, delay) => { delays.push(delay); resolve() })
  let calls = 0
  api.fetchGenerationJob = async id => {
    assert.equal(id, 'poster')
    if (++calls === 1) throw new TypeError('offline')
    if (calls === 2) throw Object.assign(new Error('busy'), { status: 503 })
    return completed
  }
  await studio.startGenerate()
  assert.equal(start.mock.callCount(), 1)
  assert.deepEqual(delays, [1000, 2000])
  assert.equal(state.error, '')
  assert.equal(state.generated, true)
  assert.equal(storage.size, 0)
})

test('prolonged outage retains the job and resumes without a second POST', async t => {
  prepareGeneration()
  const start = t.mock.method(api, 'startPosterTemplateGeneration')
  t.mock.method(window, 'setTimeout', resolve => resolve())
  api.fetchGenerationJob = async () => { throw new TypeError('offline') }
  await studio.startGenerate()
  assert.deepEqual([...storage.values()], ['poster'])
  assert.equal(state.generating, false)
  api.fetchGenerationJob = async () => completed
  await studio.resumePendingGeneration()
  assert.equal(start.mock.callCount(), 1)
  assert.equal(storage.size, 0)
  assert.equal(state.generated, true)
})

test('returning during generation reuses the poller and keeps results completed away', async () => {
  prepareGeneration()
  const gate = Promise.withResolvers()
  let polls = 0
  api.fetchGenerationJob = async () => { polls++; return gate.promise }
  const running = studio.startGenerate()
  await Promise.resolve()
  assert.equal(await studio.resumePendingGeneration(), true)
  studio.preserveStudio()
  gate.resolve(completed)
  await running
  assert.equal(studio.consumeStudioResume(), true)
  assert.equal(studio.consumeStudioResume(), false)
  assert.equal(polls, 1)
  assert.equal(state.editorDocument.title, 'done')
})

test('missing job is terminal and does not trigger retries', async () => {
  prepareGeneration()
  let calls = 0
  api.fetchGenerationJob = async () => {
    calls++
    throw Object.assign(new Error('missing'), { status: 404 })
  }
  await studio.startGenerate()
  assert.equal(calls, 1)
  assert.equal(state.error, 'missing')
  assert.equal(storage.size, 0)
})

test('repeat selection and switching templates preserve text and list drafts', async () => {
  studio.reset()
  studio.selectStyle('editorial')
  studio.setText('title', 'original')
  studio.selectStyle('editorial')
  assert.equal(state.copy.title, 'original')
  api.fetchPosterTemplate = async templateId => ({
    templateId, style: {}, fields: [{ key: 'title', type: 'text' }, { key: 'features', type: 'list', maxItems: 2 }],
  })
  await studio.selectDynamicTemplate('one')
  studio.setText('title', 'custom')
  studio.setList('features', 1, 'second')
  await studio.selectDynamicTemplate('one')
  assert.equal(state.copy.title, 'custom')
  await studio.selectDynamicTemplate('two')
  assert.equal(state.copy.title, '')
  studio.selectStyle('editorial')
  assert.equal(state.copy.title, 'original')
  await studio.selectDynamicTemplate('one')
  assert.deepEqual(state.copy, { title: 'custom', features: ['', 'second'] })
})

test('cancelling replacement preserves the current work and document', async t => {
  t.mock.method(window, 'confirm', () => false)
  Object.assign(state, { generated: true, editingWorkId: 'existing', editorDocument: { title: 'unsaved' } })
  await studio.setFile(file('replacement'))
  assert.equal(state.editingWorkId, 'existing')
  assert.equal(state.editorDocument.title, 'unsaved')
  assert.equal(state.generated, true)
})

test('identical documents do not advance the edit version', () => {
  const version = state.docVersion
  studio.updateEditorDocument({ title: 'unsaved' })
  assert.equal(state.docVersion, version)
  studio.updateEditorDocument({ title: 'edited' })
  assert.equal(state.docVersion, version + 1)
})

test('draft restores copy and document, then regenerates from the existing cutout', async () => {
  const { useAuth } = await server.ssrLoadModule('/src/composables/useAuth.ts')
  const { useStudioDraft } = await server.ssrLoadModule('/src/composables/useStudioDraft.ts')
  const { useWorks } = await server.ssrLoadModule('/src/composables/useWorks.ts')
  const auth = useAuth()
  auth.state.status = 'guest'
  const drafts = useStudioDraft()
  studio.reset()
  await Promise.resolve()
  drafts.initializeDraft(false)
  prepareGeneration()
  Object.assign(state, { generated: true, cutoutUrl: '/generated/upload/product_cutout.png',
    editorDocument: { canvas: { width: 80, height: 100 }, elements: [], title: 'my work' } })
  studio.step.value = 3
  await Promise.resolve()
  drafts.persist()
  assert.match(drafts.saveStatus.value, /草稿/)
  Object.assign(state, { editorDocument: null, sourceFile: null, style: null, copy: {}, cutoutUrl: '' })
  assert.equal(drafts.initializeDraft(true), true)
  assert.equal(state.editorDocument.title, 'my work')
  assert.equal(state.copy.title, 'example')
  assert.equal(state.style, 'dynamic:x')
  assert.equal(state.sourceFile, null)
  assert.equal(studio.canRegenerate.value, true)
  const calls = []
  globalThis.fetch = async url => {
    calls.push(String(url))
    return new Response(new Blob(['cutout'], { type: 'image/png' }))
  }
  api.startPosterTemplateGeneration = async input => {
    calls.push([input.uploadJobId, input.content.title, await input.image.text()])
    return { jobId: 'poster' }
  }
  api.fetchGenerationJob = async () => completed
  await studio.startGenerate()
  assert.deepEqual(calls, ['https://studio.example/generated/upload/product_cutout.png',
    ['upload', 'example', 'cutout']])
  const works = useWorks()
  works.state.savedVersion = state.docVersion
  await Promise.resolve()
  assert.equal(storage.size, 0)
  assert.equal(drafts.saveStatus.value, '已保存到我的作品')
})

test('missing or expired regeneration inputs never discard the current poster', async () => {
  state.sourceFile = null
  state.cutoutFile = null
  state.cutoutUrl = ''
  assert.equal(studio.canRegenerate.value, false)
  await studio.startGenerate()
  assert.match(state.error, /商品图/)
  state.cutoutUrl = '/generated/upload/missing.png'
  globalThis.fetch = async () => new Response(null, { status: 404 })
  await studio.startGenerate()
  assert.match(state.error, /重新上传/)
  assert.equal(state.generated, true)
  assert.equal(state.editorDocument.title, 'done')
})

test('blocked browser storage never claims a successful draft save', async t => {
  const { useStudioDraft } = await server.ssrLoadModule('/src/composables/useStudioDraft.ts')
  t.mock.method(window.sessionStorage, 'setItem', () => { throw new Error('quota') })
  studio.updateEditorDocument({ title: 'latest' })
  await Promise.resolve()
  const drafts = useStudioDraft()
  drafts.persist()
  assert.match(drafts.saveStatus.value, /失败/)
  assert.equal(drafts.needsDraft.value, true)
})

test('recovery of a running job keeps the template and upload for the next generation', async () => {
  const { useStudioDraft } = await server.ssrLoadModule('/src/composables/useStudioDraft.ts')
  const drafts = useStudioDraft()
  studio.reset()
  await Promise.resolve()
  prepareGeneration()
  state.cutoutUrl = '/generated/upload/product_cutout.png'
  studio.pendingGeneration.value = 'pending'
  drafts.persist()
  Object.assign(state, { dynamicTemplate: null, uploadJobId: '', style: null, copy: {}, sourceFile: null })
  assert.equal(drafts.initializeDraft(true), true)
  api.fetchGenerationJob = async () => completed
  await studio.resumePendingGeneration()
  assert.equal(state.generated, true)
  assert.equal(state.dynamicTemplate.templateId, 'x')
  assert.equal(state.uploadJobId, 'upload')
  assert.equal(studio.canRegenerate.value, true)
  studio.reset()
  await Promise.resolve()
  assert.equal(storage.size, 0)
})

function mockCutoutDelays(t) {
  t.mock.method(window, 'setTimeout', (fn, delay) => {
    if (delay === 500) fn()
    return 0
  })
}

test('404, gateway errors and HTML results show the original, never a successful cutout', async t => {
  mockCutoutDelays(t)
  for (const status of [404, 502, 200]) {
    let attempts = 0
    globalThis.fetch = async () => {
      attempts++
      return new Response('<html>error</html>', { status, headers: { 'content-type': 'text/html' } })
    }
    await studio.setFile(file('product.png'))
    assert.equal(attempts, 2)
    assert.equal(state.removing, false)
    assert.equal(state.image, state.originalImage)
    assert.equal(state.bgRemoved, false)
    assert.equal(state.cutoutFile, null)
    assert.equal(state.uploadJobId, '')
    assert.equal(studio.canNext.value, false)
    assert.ok(state.error)
  }
})

test('failure to decode a PNG releases temporary URLs and the retry button reuses the file', async t => {
  mockCutoutDelays(t)
  const revoked = t.mock.method(URL, 'revokeObjectURL')
  globalThis.fetch = async () => new Response(new Blob(['preview'], { type: 'image/png' }))
  const decode = t.mock.method(Image.prototype, 'decode', async () => {
    throw new DOMException('broken', 'EncodingError')
  })
  await studio.setFile(file('broken.png'))
  assert.equal(state.bgRemoved, false)
  assert.equal(state.image, state.originalImage)
  assert.ok(revoked.mock.callCount() >= 2)
  assert.match(state.error, /损坏/)
  decode.mock.restore()
  const original = state.sourceFile
  await studio.retryCutout()
  assert.equal(state.sourceFile, original)
  assert.equal(state.bgRemoved, true)
  assert.equal(state.error, '')
  assert.equal(studio.canNext.value, true)
  assert.notEqual(state.image, state.originalImage)
  assert.match(state.image, /^blob:/)
})

test('transient result failure retries GET without repeating upload and reuses a blob preview', async t => {
  mockCutoutDelays(t)
  const upload = t.mock.method(api, 'cutoutProduct')
  let gets = 0
  globalThis.fetch = async (_, options) => {
    assert.equal(options.credentials, 'include')
    if (++gets === 1) throw new TypeError('network')
    return new Response(new Blob(['preview'], { type: 'image/png' }))
  }
  await studio.setFile(file('retry.png'))
  assert.equal(gets, 2)
  assert.equal(upload.mock.callCount(), 1)
  assert.match(state.image, /^blob:/)
  assert.equal(state.cutoutUrl, 'retry.png')
  assert.equal(await state.cutoutFile.text(), 'preview')
  studio.onPreviewError({ target: { getAttribute: () => state.image } })
  assert.equal(state.bgRemoved, false)
  assert.equal(state.image, state.originalImage)
})

test('upload timeout leaves the original file and exits progress', async t => {
  t.mock.method(api, 'cutoutProduct', async (_, signal) => {
    assert.ok(signal instanceof AbortSignal)
    throw new DOMException('time limit', 'TimeoutError')
  })
  await studio.setFile(file('slow.png'))
  assert.match(state.error, /超时/)
  assert.equal(state.removing, false)
  assert.equal(state.image, state.originalImage)
  assert.equal(state.bgRemoved, false)
  assert.equal(state.cutoutProgress, '')
})

test('replacing an in-flight upload aborts it and the successful image downloads only once', async t => {
  let firstSignal
  t.mock.method(api, 'cutoutProduct', async (image, signal) => {
    if (image.name === 'first.png') {
      firstSignal = signal
      return new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)))
    }
    return { jobId: 'second', cutoutUrl: '/generated/second/product_cutout.png' }
  })
  let count = 0
  globalThis.fetch = async () => {
    count++
    return new Response(new Blob(['second'], { type: 'image/png' }))
  }
  const first = studio.setFile(file('first.png'))
  await studio.setFile(file('second.png'))
  await first
  assert.equal(firstSignal.aborted, true)
  assert.equal(state.uploadJobId, 'second')
  assert.equal(state.error, '')
  assert.equal(count, 1)
  assert.match(state.image, /^blob:/)
  studio.reset()
})
