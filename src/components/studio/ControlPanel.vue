<script setup lang="ts">
import { computed, ref } from 'vue'
import { useStudio } from '@/composables/useStudio'
import { useWorks } from '@/composables/useWorks'
import { assetUrl, deletePosterTemplate, type PosterTemplateSummary } from '@/services/posterApi'
import CopyVariantCard from './CopyVariantCard.vue'

const {
  state,
  step,
  steps,
  styles,
  dynamicTemplates,
  loadingTemplates,
  isDynamicTemplate,
  selectedStyle,
  selectStyle,
  selectDynamicTemplate,
  genSteps,
  canNext,
  canRegenerate,
  next,
  back,
  applyCopywriting,
  generateCopySuggestions,
  translateName,
  refineCopywriting,
  selectCandidate,
  pendingGeneration,
  resumePendingGeneration,
  startGenerate,
  reset,
  setFile,
  retryCutout,
  textValue,
  setText,
  listValue,
  setList,
  previewTitle,
} = useStudio()

const { state: worksState, isDirty } = useWorks()
const fileInput = ref<HTMLInputElement | null>(null)
const deletingTemplateId = ref('')
const templateActionError = ref('')
const orderedFields = computed(() => {
  const priority: Record<string, number> = { title: 0, subtitle: 1 }
  return state.fields
    .map((field, index) => ({ field, index }))
    .sort((a, b) => (priority[a.field.key] ?? 2) - (priority[b.field.key] ?? 2) || a.index - b.index)
    .map(({ field }) => field)
})
const builtinFreeCount = computed(() => dynamicTemplates.value.filter((item) => item.builtin).length)
const customTemplateCount = computed(() => dynamicTemplates.value.filter((item) => !item.builtin).length)
function openPicker() {
  fileInput.value?.click()
}
function onPick(e: Event) {
  const target = e.target as HTMLInputElement
  const f = target.files?.[0]
  if (f) setFile(f)
  target.value = ''
}
function restartStudio() {
  if ((pendingGeneration.value || (state.editorDocument && isDirty.value)) &&
      !window.confirm('重新开始会清除当前草稿和任务记录，确定继续吗？')) return
  reset()
}

function chooseCandidate(index: number) {
  if (index === state.selectedCandidateIndex || worksState.saving) return
  const hasUnsavedEdits = isDirty.value && state.docVersion !== state.candidateDocVersion
  if (hasUnsavedEdits && !window.confirm('切换方案会丢弃当前未保存的图层编辑。继续切换？')) return
  selectCandidate(index)
}

async function removeTemplate(item: PosterTemplateSummary) {
  if (item.builtin || deletingTemplateId.value) return
  if (!window.confirm(`确定删除模板「${item.name}」吗？删除后无法恢复，已有作品不受影响。`)) return
  deletingTemplateId.value = item.templateId
  templateActionError.value = ''
  try {
    await deletePosterTemplate(item.templateId)
    state.dynamicTemplates = state.dynamicTemplates.filter(
      (template) => template.templateId !== item.templateId,
    )
    if (state.dynamicTemplate?.templateId === item.templateId) {
      state.dynamicTemplate = null
      state.style = null
      state.fields = []
      state.copy = {}
      state.copywriting = []
      state.aiWarning = ''
    }
  } catch (reason) {
    templateActionError.value = reason instanceof Error ? reason.message : '删除模板失败。'
  } finally {
    deletingTemplateId.value = ''
  }
}
</script>

<template>
  <aside
    class="flex h-full min-h-[340px] w-full flex-col border-t border-warm-300 md:w-[380px] md:border-l md:border-t-0"
  >
    <!-- 头部 -->
    <div class="shrink-0 border-b border-warm-300 px-7 py-5">
      <p class="font-mono text-[10px] uppercase tracking-[0.2em] text-ink-faint">
        {{ steps[step].no }} · {{ steps[step].en }}
      </p>
      <h2 class="mt-1 font-display text-2xl">{{ steps[step].title }}</h2>
    </div>

    <!-- 内容 -->
    <div class="flex-1 overflow-y-auto px-7 py-6">
      <!-- 0 上传 -->
      <div v-if="step === 0" class="space-y-5">
        <p class="text-sm leading-relaxed text-ink-soft">上传一张主体清晰的商品照片。</p>
        <input ref="fileInput" type="file" accept="image/*" class="hidden" @change="onPick" />
        <button type="button" class="btn-rect" @click="openPicker">
          {{ state.image ? '更换图片' : '选择图片' }}
        </button>
        <ul class="space-y-2 text-sm text-ink-faint">
          <li>· 支持 JPG / PNG，可直接粘贴（Cmd+V）</li>
          <li>· 商品越清晰，效果越好</li>
        </ul>
        <div v-if="state.image && state.removing" class="flex items-center gap-2 text-sm text-ink-soft">
          <span class="dot-pulse"></span> {{ state.cutoutProgress }}
        </div>
        <div v-else-if="state.bgRemoved" class="flex items-center gap-2 text-sm text-sage">
          <span class="font-mono">✓</span> 已识别商品主体 · 背景已去除
        </div>
        <p v-if="state.error" role="alert" class="text-sm text-red-700">{{ state.error }}</p>
        <button
          v-if="state.sourceFile && !state.removing && !state.bgRemoved"
          type="button" class="btn-rect" @click="retryCutout"
        >重新抠图</button>
      </div>

      <!-- 1 风格 -->
      <div v-else-if="step === 1" class="space-y-4">
        <p class="text-sm leading-relaxed text-ink-soft">
          选择海报的视觉风格。
        </p>
        <section class="space-y-6 border border-warm-300 bg-paper p-4">
          <div>
            <div class="flex items-center justify-between gap-3">
              <div class="flex items-baseline gap-2">
                <span class="font-mono text-[10px] uppercase tracking-[0.16em] text-sage">Fixed</span>
                <h3 class="font-display text-lg leading-none">固定模板</h3>
              </div>
              <span class="text-[10px] text-ink-faint">{{ styles.length }} 套 · 系统内置</span>
            </div>
            <div class="mt-3 space-y-2">
              <div
                v-for="item in styles"
                :key="item.key"
                class="relative min-h-[76px] pl-5"
              >
                <div
                  class="pointer-events-none absolute left-0 top-1/2 z-10 w-14 -translate-y-1/2 -rotate-2 border-[3px] border-paper bg-warm-100 shadow-[0_5px_14px_rgba(43,39,35,0.2)]"
                  aria-hidden="true"
                >
                  <img
                    :src="item.preview"
                    :alt="`${item.name}风格预览`"
                    class="aspect-[3/4] w-full bg-warm-100 object-contain"
                    draggable="false"
                  />
                </div>
                <button
                  type="button"
                  class="flex min-h-[76px] w-full items-center gap-3 border py-2.5 pl-11 pr-3 text-left transition-colors hover:border-ink/50"
                  :class="state.style === item.key ? 'border-ink bg-warm-100' : 'border-warm-300'"
                  @click="selectStyle(item.key)"
                >
                  <span class="min-w-0 flex-1">
                    <span class="flex items-center gap-1.5">
                      <span class="block font-display text-lg leading-tight">{{ item.name }}</span>
                      <span class="shrink-0 border border-sage/40 bg-sage/10 px-1 text-[9px] leading-4 text-sage">系统</span>
                    </span>
                    <span class="mt-0.5 block text-sm leading-snug text-ink-soft">{{ item.desc }}</span>
                  </span>
                  <span class="shrink-0 font-mono text-[10px] uppercase tracking-[0.12em] text-ink-faint">
                    {{ item.en }}
                  </span>
                </button>
              </div>
            </div>
          </div>

          <div>
            <div class="flex items-center justify-between gap-3">
              <div class="flex items-baseline gap-2">
                <span class="font-mono text-[10px] uppercase tracking-[0.16em] text-sage">Free</span>
                <h3 class="font-display text-lg leading-none">自由模板</h3>
              </div>
              <span class="text-[10px] text-ink-faint">
                {{ builtinFreeCount }} 套系统内置<template v-if="customTemplateCount"> · {{ customTemplateCount }} 套个人</template>
              </span>
            </div>
            <p v-if="loadingTemplates" class="mt-3 text-xs text-ink-faint">正在加载模板…</p>
            <p v-else-if="!dynamicTemplates.length" class="mt-3 text-xs text-ink-faint">
              还没有自由模板，请先从“解析参考海报”入口创建。
            </p>
            <div v-else class="mt-3 space-y-2">
              <div
                v-for="item in dynamicTemplates"
                :key="item.templateId"
                class="relative flex min-h-[76px] items-stretch gap-2 pl-5"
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
                    :style="{
                      background: item.backgroundColor || '#f5f5f5',
                    }"
                  >{{ item.name.slice(0, 1) }}</span>
                </div>
                <button
                  type="button"
                  class="flex min-w-0 flex-1 items-center border py-2.5 pl-11 pr-3 text-left transition-colors hover:border-ink/50"
                  :class="state.dynamicTemplate?.templateId === item.templateId ? 'border-ink bg-warm-100' : 'border-warm-300'"
                  @click="selectDynamicTemplate(item.templateId)"
                >
                  <span class="min-w-0">
                    <span class="flex items-center gap-1.5">
                      <span class="block truncate font-display text-lg">{{ item.name }}</span>
                      <span
                        v-if="item.builtin"
                        class="shrink-0 border border-sage/40 bg-sage/10 px-1 text-[9px] leading-4 text-sage"
                      >系统</span>
                    </span>
                    <span class="mt-1 block text-xs text-ink-faint">
                      {{ item.layerCount }} 图层 · {{ item.fieldCount }} 字段
                    </span>
                  </span>
                </button>
                <div v-if="!item.builtin" class="flex shrink-0 flex-col gap-1">
                  <RouterLink
                    :to="`/template-editor/${item.templateId}`"
                    class="flex flex-1 items-center justify-center border border-warm-300 px-3 text-xs hover:border-ink"
                  >
                    编辑
                  </RouterLink>
                  <button
                    type="button"
                    class="flex items-center justify-center border border-red-200 px-3 text-[10px] text-red-700 hover:border-red-500 hover:bg-red-50 disabled:opacity-40"
                    :disabled="deletingTemplateId === item.templateId"
                    @click="removeTemplate(item)"
                  >{{ deletingTemplateId === item.templateId ? '删除中…' : '删除' }}</button>
                </div>
                <span
                  v-else
                  class="flex items-center border border-warm-300 bg-warm-100 px-2 text-[10px] text-ink-faint"
                >只读</span>
              </div>
            </div>
            <p v-if="templateActionError" class="mt-2 text-xs text-red-700">{{ templateActionError }}</p>
            <RouterLink to="/template-import" class="btn-link mt-4 inline-flex text-xs">
              解析新的参考海报 →
            </RouterLink>
          </div>
        </section>
        <p v-if="selectedStyle" class="text-xs text-ink-faint">当前选择：{{ selectedStyle.name }}</p>
      </div>

      <!-- 2 信息与文案 -->
      <div v-else-if="step === 2" class="space-y-6">
        <div class="flex items-center justify-between gap-3 border-b border-warm-300 pb-4">
          <div>
            <p class="font-display text-lg leading-snug">AI 宣传文案推荐</p>
            <p class="mt-1 text-xs text-ink-faint">视觉模型会结合商品图片，按当前风格的条目生成文案。</p>
          </div>
          <button
            type="button"
            class="btn-rect whitespace-nowrap px-3 py-2 text-xs"
            :disabled="state.analyzing || !state.uploadJobId"
            @click="generateCopySuggestions()"
          >{{ state.analyzing ? '推荐中…' : 'AI 推荐' }}</button>
        </div>
        <p v-if="isDynamicTemplate" class="text-xs text-ink-faint">
          AI 会按当前动态模板的字段生成文案，仍可手动修改。
        </p>
        <p v-if="state.aiWarning" class="text-xs leading-relaxed text-red-700">{{ state.aiWarning }}</p>
        <div v-if="state.copywriting.length" class="space-y-3">
          <p class="text-sm text-ink-soft">AI 文案建议（可逐条提意见，或一键应用）</p>
          <CopyVariantCard
            v-for="(item, index) in state.copywriting"
            :key="index"
            :variant="item"
            :fields="state.fields"
            :index="index"
            :busy="state.refiningIndex >= 0"
            @apply="applyCopywriting(item)"
            @refine="refineCopywriting(index, $event)"
          />
        </div>
        <p v-if="state.error" class="text-sm text-red-700">{{ state.error }}</p>
        <div class="space-y-5">
          <p class="text-sm text-ink-soft">也可以直接修改下面的内容：</p>
          <p v-if="!state.fields.length" class="text-xs text-ink-faint">正在加载当前风格的文案条目…</p>
          <label v-for="field in orderedFields" :key="field.key" class="block">
            <div class="flex items-center justify-between gap-3">
              <p class="font-display text-lg leading-snug">{{ field.label }}</p>
              <button
                v-if="!isDynamicTemplate && field.key === 'title' && state.fields.some((item) => item.key === 'subtitle')"
                type="button"
                class="text-xs text-sage disabled:opacity-40"
                :disabled="state.translating || !textValue('subtitle').trim()"
                @click="translateName"
              >{{ state.translating ? '生成中…' : '生成英文名' }}</button>
            </div>
            <template v-if="field.kind === 'text'">
              <input
                class="field-input mt-2"
                :value="textValue(field.key)"
                :maxlength="field.maxChars"
                :placeholder="field.key === 'title' ? '例如：Strawberry Danish' : field.label"
                @input="setText(field.key, ($event.target as HTMLInputElement).value)"
              />
            </template>
            <template v-else>
              <input
                v-for="index in field.maxItems"
                :key="index"
                class="field-input mt-2"
                :value="listValue(field.key, index - 1)"
                :maxlength="field.maxChars"
                :placeholder="`${field.label} ${index}`"
                @input="setList(field.key, index - 1, ($event.target as HTMLInputElement).value)"
              />
            </template>
          </label>
        </div>
      </div>

      <!-- 2 生成 -->
      <div v-else class="space-y-5">
        <p v-if="pendingGeneration && !state.generating" class="text-sm text-ink-soft">
          生成任务已保留，继续查询不会重复生成。
        </p>
        <template v-else-if="!state.generating && !state.generated">
          <p class="text-sm leading-relaxed text-ink-soft">一切就绪，让 AI 开始为它创作。</p>
          <div class="space-y-1.5 border-t border-warm-300 pt-4 text-sm text-ink-soft">
            <p>商品：{{ previewTitle || '—' }}</p>
            <p>风格：{{ selectedStyle?.name ?? '—' }}</p>
          </div>
        </template>

        <template v-else-if="state.generating">
          <p class="text-sm text-ink-soft">作品正在被创造…</p>
          <p v-if="state.dynamicTemplate" class="text-xs text-ink-faint">
            每完成一步都会在这里更新，不需要等待整张海报生成完毕。
          </p>
          <div class="border-t border-warm-300 pt-4">
            <p class="mb-3 font-mono text-[10px] uppercase tracking-[0.18em] text-ink-faint">生成步骤</p>
            <ul v-if="state.dynamicTemplate" class="space-y-3" aria-live="polite">
            <li v-if="!state.generationEvents.length" class="flex items-center gap-3 text-sm text-ink-faint">
              <span class="dot-pulse"></span>
              正在提交生成任务…
            </li>
            <li v-for="event in state.generationEvents" :key="event.key" class="flex items-start gap-3 text-sm">
              <span
                class="mt-0.5 w-4 font-mono"
                :class="event.status === 'done' ? 'text-sage' : event.status === 'failed' ? 'text-red-700' : 'text-ink'"
              >
                {{ event.status === 'done' ? '✓' : event.status === 'failed' ? '×' : '·' }}
              </span>
              <span :class="event.status === 'done' ? 'text-ink' : event.status === 'failed' ? 'text-red-700' : 'text-ink-soft'">
                {{ event.message }}
                <span v-if="event.status === 'running'" class="ml-1 inline-block animate-pulse text-sage">…</span>
              </span>
            </li>
            </ul>
            <ul v-else class="space-y-4" aria-live="polite">
              <li v-for="(g, i) in genSteps" :key="g" class="flex items-center gap-3 text-sm">
                <span
                  class="w-4 font-mono"
                  :class="i < state.genStep ? 'text-sage' : i === state.genStep ? 'text-ink' : 'text-ink-faint'"
                >
                  {{ i < state.genStep ? '✓' : i === state.genStep ? '·' : '' }}
                </span>
                <span :class="i <= state.genStep ? 'text-ink' : 'text-ink-faint'">{{ g }}</span>
                <span v-if="state.generating && i === state.genStep" class="text-sage animate-pulse">…</span>
              </li>
            </ul>
          </div>
        </template>

        <template v-else>
          <div class="flex items-center gap-2 text-sage">
            <span class="font-mono">✓</span>
            <span>生成完成，共 {{ state.candidates.length }} 个方案</span>
          </div>
          <p v-if="!state.editingWorkId && !canRegenerate" class="text-sm text-ink-soft">
            当前海报可继续编辑。重新生成需要重新上传商品并填写文案。
          </p>
          <div class="grid grid-cols-3 gap-2">
            <button
              v-for="(candidate, index) in state.candidates"
              :key="candidate.id"
              type="button"
              class="overflow-hidden border p-1"
              :class="index === state.selectedCandidateIndex ? 'border-ink' : 'border-warm-300'"
              :disabled="worksState.saving"
              @click="chooseCandidate(index)"
            >
              <img :src="candidate.previewUrl" :alt="candidate.name" class="aspect-[4/5] w-full object-cover" />
              <span class="mt-1 block truncate text-[10px]">{{ index === 0 ? '推荐 · ' : '' }}{{ candidate.name }}</span>
            </button>
          </div>
        </template>
        <p v-if="state.error" class="text-sm text-red-700">{{ state.error }}</p>
      </div>
    </div>

    <!-- 底部操作 -->
    <div class="shrink-0 border-t border-warm-300 px-7 py-5">
      <div v-if="step < 3" class="flex items-center gap-3">
        <button v-if="step > 0" type="button" class="btn-rect" @click="back">上一步</button>
        <button type="button" class="btn-cta flex-1" :disabled="!canNext" :class="{ 'opacity-40': !canNext }" @click="next">
          下一步
        </button>
      </div>

      <div v-else>
        <div v-if="pendingGeneration && !state.generating" class="flex gap-3">
          <button type="button" class="btn-cta flex-1" @click="resumePendingGeneration">继续查询</button>
          <button type="button" class="btn-rect" @click="restartStudio">重新开始</button>
        </div>
        <button
          v-else-if="!state.generating && !state.generated"
          type="button"
          class="btn-cta w-full"
          @click="startGenerate"
        >
          开始生成
        </button>
        <div v-else-if="state.generated" class="flex gap-3">
          <button v-if="!state.editingWorkId && canRegenerate" type="button" class="btn-rect min-w-0 flex-1 whitespace-nowrap px-4" @click="startGenerate">重新生成</button>
          <button type="button" class="btn-cta min-w-0 flex-1 whitespace-nowrap px-4 text-[1.15rem]" @click="restartStudio">重新开始</button>
        </div>
        <div v-else class="text-center text-sm text-ink-faint">创作中…</div>
      </div>
    </div>
  </aside>
</template>
