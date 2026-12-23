<script setup lang="ts">
import { ref, computed, onBeforeUnmount, watch } from 'vue'
import { useStudio } from '@/composables/useStudio'
import PosterPreview from './PosterPreview.vue'
import LayerEditor from './LayerEditor.vue'
import CutoutPainter from './CutoutPainter.vue'

const {
  state,
  step,
  selectedCandidate,
  selectedStyle,
  previewTitle,
  setFile,
  onPreviewError,
  updateEditorDocument,
  applyManualCutout,
} = useStudio()

const dragging = ref(false)
const painterOpen = ref(false)
const tipIndex = ref(0)
let tipTimer: number | null = null

const designTips = [
  '留白不是浪费，是画面的呼吸。',
  '一张海报只保留一个最强视觉焦点。',
  '标题与正文至少拉开两个层级差。',
  '深色底上的细字，优先增加字重。',
  '商品主色更适合做点缀，不必铺满画面。',
  '主色、辅色、强调色，三色以内通常最稳。',
  '对齐比居中更重要，边缘要有统一基准。',
  '行距太紧会让信息显得拥挤。',
  '标题行数增加时，层级关系要更明确。',
  '同一组信息尽量只使用一种对齐方式。',
  '给画布四周留出安全边距，避免裁切。',
  '商品周围保持干净，装饰不要抢主体。',
  '价格靠大小和反差建立优先级。',
  '装饰要服务信息，而不是为了填满空白。',
  '模糊适合制造景深，不要用于正文。',
  '同一画面的阴影方向应保持一致。',
  '低透明度元素更适合放在背景层。',
  '竖排文字适合短标题，不适合长说明。',
  '小字号正文慎用书法体和装饰字体。',
  '中文字距略微增加，可以提升呼吸感。',
  '数字与英文混排时，注意视觉字高一致。',
  '背景纹理要能感知，但不能干扰阅读。',
  '高饱和色面积越大，视觉疲劳越明显。',
  '同色系搭配可以靠明度差建立层次。',
  '旋转元素宜少而精，过多会分散焦点。',
  '边框负责区分层级，不负责填满空白。',
  '复杂图案可以降低透明度后退到背景层。',
  '抠图边缘越自然，主体与背景越统一。',
  '顶部信息宜轻，底部信息宜稳。',
  '导出前按最远观看距离检查文字可读性。',
] as const

const currentTip = computed(() => designTips[tipIndex.value])

function stopTipRotation() {
  if (tipTimer !== null) {
    window.clearInterval(tipTimer)
    tipTimer = null
  }
}

function startTipRotation() {
  stopTipRotation()
  tipIndex.value = 0
  tipTimer = window.setInterval(() => {
    tipIndex.value = (tipIndex.value + 1) % designTips.length
  }, 6000)
}

watch(
  () => state.generating && step.value === 3,
  (active) => {
    if (active) startTipRotation()
    else stopTipRotation()
  },
  { immediate: true },
)

onBeforeUnmount(stopTipRotation)

const posterStyle = computed(() => selectedStyle.value ?? {
  bg: '#f3efe6', fg: '#2b2723', name: '学习版式', en: 'Learned Layout',
})

const buildStep = computed(() => {
  if (step.value !== 3) return 3
  return state.generating ? state.genStep : 3
})

function onDragOver(e: DragEvent) {
  e.preventDefault()
  dragging.value = true
}
function onDragLeave() {
  dragging.value = false
}
function onDrop(e: DragEvent) {
  e.preventDefault()
  dragging.value = false
  const file = e.dataTransfer?.files?.[0]
  if (file) setFile(file)
}

async function applyPainter(payload: { keepMask: Blob; eraseMask: Blob }) {
  try {
    await applyManualCutout(payload.keepMask, payload.eraseMask)
    painterOpen.value = false
  } catch {
    // Error remains visible in the shared studio state.
  }
}
</script>

<template>
  <div
    class="flex h-full min-h-0 w-full min-w-0 justify-center overflow-x-hidden p-5 md:p-8"
    :class="state.generated ? 'items-start overflow-y-auto xl:overflow-y-hidden' : 'items-center overflow-y-auto'"
  >
    <!-- 步骤 0：上传 -->
    <div v-if="step === 0" class="w-full max-w-xl">
      <p class="mb-4 flex items-baseline gap-1.5 text-xs leading-relaxed text-ink-soft">
        <span class="shrink-0 font-mono text-[10px] font-semibold tracking-[0.16em] text-sage">TIP：</span>
        <span>与物品色差较大的纯色背景有助于获得更精准的物品图</span>
      </p>
      <div
        v-if="!state.image"
        class="flex flex-col items-center justify-center border border-dashed px-8 py-20 text-center transition-colors"
        :class="dragging ? 'border-sage bg-sage/5' : 'border-warm-300'"
        @dragover="onDragOver"
        @dragleave="onDragLeave"
        @drop="onDrop"
      >
        <svg
          viewBox="0 0 24 24"
          class="h-10 w-10 text-ink-faint"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <rect x="3" y="3" width="18" height="18" rx="2" />
          <circle cx="8.5" cy="8.5" r="1.5" />
          <path d="M21 15l-5-5L5 21" />
        </svg>
        <p class="mt-6 font-display text-2xl">把商品放到画布上</p>
        <p class="mt-3 text-sm text-ink-faint">拖入图片，或点击右侧「选择图片」</p>
      </div>

      <div v-else>
        <div v-if="state.removing" class="relative overflow-hidden border border-warm-300">
          <img :src="state.image" alt="商品" class="w-full" />
          <div class="absolute inset-0 flex items-center justify-center bg-paper/70">
            <p class="flex items-center gap-2 text-sm text-ink-soft">
              <span class="dot-pulse"></span> {{ state.cutoutProgress }}
            </p>
          </div>
        </div>
        <figure v-else>
          <div class="flex justify-center border border-warm-300">
            <div class="cutout-checkerboard flex justify-center">
              <img :src="state.image" alt="商品" @error="onPreviewError" class="block max-h-96 max-w-full object-contain" />
            </div>
          </div>
          <figcaption class="mt-3 flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.18em]">
            <span class="flex items-center gap-3">
              <span v-if="state.bgRemoved" class="text-sage">✓ 已去除背景</span>
              <span v-else class="text-ink-soft">原图 · 尚未去除背景</span>
              <button
                v-if="state.bgRemoved && state.uploadJobId && state.originalImage"
                type="button"
                class="btn-rect px-3 py-1 text-xs"
                @click="painterOpen = true"
              >{{ state.cutoutManuallyRefined ? '继续局部涂抹' : '局部涂抹：擦除 / 补回' }}</button>
            </span>
            <span v-if="!state.originalImage" class="text-ink-faint">局部涂抹需重新上传原图</span>
            <span class="text-ink-faint">{{ state.imageName }}</span>
          </figcaption>
        </figure>
      </div>
    </div>

    <LayerEditor
      v-else-if="state.generated && state.editorDocument"
      :document="state.editorDocument"
      @update:document="updateEditorDocument"
    />

    <!-- 步骤 1 / 2 / 3：风格、文案与海报预览 -->
    <div v-else class="w-full max-w-md">
      <div
        v-if="step === 3 && state.generating"
        class="breathing-poster relative aspect-[3/4] w-full overflow-hidden bg-warm-100 shadow-sm"
      >
        <div class="absolute inset-8 border border-sage/25"></div>
        <div class="flex h-full flex-col items-center justify-center px-10 text-center">
          <span class="breathing-orb mb-8 h-20 w-20 rounded-full bg-sage/25"></span>
          <p class="font-mono text-[10px] uppercase tracking-[0.22em] text-sage">Design Note</p>
          <Transition name="tip-fade" mode="out-in">
            <p
              :key="tipIndex"
              class="mt-4 min-h-20 font-display text-2xl leading-relaxed text-ink"
            >
              {{ currentTip }}
            </p>
          </Transition>
        </div>
      </div>
      <PosterPreview
        v-else
        :bg="posterStyle.bg"
        :fg="posterStyle.fg"
        :title="previewTitle"
        :tag="posterStyle.en"
        :image="state.image"
        :generated-image="selectedCandidate?.previewUrl"
        :build-step="buildStep"
      />
      <p class="mt-5 text-center font-mono text-[10px] uppercase tracking-[0.18em] text-ink-faint">
        <template v-if="step === 1">Fig. 01 — {{ selectedStyle?.name ?? '风格' }}</template>
        <template v-else-if="step === 2">Fig. 01 — 预览</template>
        <template v-else-if="state.generated">Fig. 02 — 已完成 · 共 {{ state.candidates.length }} 个方案</template>
        <template v-else-if="state.generating">Fig. 02 — 生成中</template>
        <template v-else>Fig. 02 — 学习版式 · 准备就绪</template>
      </p>
    </div>

    <CutoutPainter
      :open="painterOpen"
      :job-id="state.uploadJobId"
      :original-url="state.originalImage"
      :cutout-url="state.editorCutoutUrl || state.cutoutUrl"
      :busy="state.refiningCutout"
      @close="painterOpen = false"
      @apply="applyPainter"
    />
  </div>
</template>

<style scoped>
.cutout-checkerboard {
  width: 100%;
  background-color: #eef1f4;
  background-image:
    linear-gradient(45deg, #cbd2d9 25%, transparent 25%),
    linear-gradient(-45deg, #cbd2d9 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #cbd2d9 75%),
    linear-gradient(-45deg, transparent 75%, #cbd2d9 75%);
  background-position: 0 0, 0 10px, 10px -10px, -10px 0;
  background-size: 20px 20px;
}

@keyframes poster-breathe {
  0%, 100% {
    transform: scale(0.985);
    opacity: 0.72;
  }
  50% {
    transform: scale(1.015);
    opacity: 1;
  }
}

.breathing-poster {
  animation: poster-breathe 4.2s ease-in-out infinite;
}

.breathing-orb {
  box-shadow: 0 0 0 0 rgba(123, 138, 114, 0.28);
  animation: poster-orb 3.2s ease-in-out infinite;
}

@keyframes poster-orb {
  0%, 100% {
    box-shadow: 0 0 0 0 rgba(123, 138, 114, 0.25);
    transform: scale(0.92);
  }
  50% {
    box-shadow: 0 0 0 24px rgba(123, 138, 114, 0);
    transform: scale(1.04);
  }
}

.tip-fade-enter-active,
.tip-fade-leave-active {
  transition: opacity 0.55s ease, transform 0.55s ease;
}

.tip-fade-enter-from {
  opacity: 0;
  transform: translateY(8px);
}

.tip-fade-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}
</style>
