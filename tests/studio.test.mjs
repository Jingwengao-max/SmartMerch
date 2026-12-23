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
        return ['assetUrl', 'cutoutProduct', 'generateCopy', 'fetchGenerationJob',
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
  state.jobId = 'B'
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

test('polling stops at the deadline and clears the stored job', async t => {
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
  assert.equal(storage.size, 0)
})
