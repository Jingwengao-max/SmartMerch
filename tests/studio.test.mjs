import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { resolve } from 'node:path'
import { createServer } from 'vite'

const api = {}
const storage = new Map()
globalThis.window = {
  setInterval, clearInterval, setTimeout,
  sessionStorage: {
    setItem: (key, value) => storage.set(key, value),
    getItem: key => storage.get(key),
    removeItem: key => storage.delete(key),
  },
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
        return ['assetUrl', 'cutoutProduct', 'refineCutout', 'generateTemplateCopy', 'refineTemplateCopy', 'generateCopy', 'fetchGenerationJob',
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
    return new Blob([name])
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
  globalThis.fetch = async () => ({ ok: true, blob: async () => new Blob(['refined']) })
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
