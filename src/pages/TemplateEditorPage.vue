<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  fetchPosterTemplate,
  updatePosterTemplate,
  type PosterTemplate,
} from '@/services/posterApi'
import { FONT_GROUPS, fontStack } from '@/data/fonts'
import {
  BACKGROUND_TEXTURES,
  backgroundTextureStyle,
} from '@/utils/backgroundTexture'

const route = useRoute()
const router = useRouter()
const templateId = String(route.params.templateId ?? '')

const template = ref<PosterTemplate | null>(null)
const selectedLayerId = ref('')
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const message = ref('')
const showAdvanced = ref(false)

const layers = computed<any[]>(() => (template.value?.layers ?? []) as any[])
const fields = computed<any[]>(() => (template.value?.fields ?? []) as any[])
const decorations = computed<any[]>(() => (template.value?.decorations ?? []) as any[])
const orderedLayers = computed(() => (
  [...layers.value].sort((a, b) => Number(a.zIndex || 0) - Number(b.zIndex || 0))
))
const selectedLayer = computed<any | null>(
  () => layers.value.find((item) => item.id === selectedLayerId.value) ?? null,
)
const scale = computed(() => {
  const canvas = template.value?.canvas
  if (!canvas) return 0.3
  return Math.min(0.38, 500 / canvas.width, 600 / canvas.height)
})
const previewWidth = computed(() => Number(template.value?.canvas.width ?? 1080) * scale.value)
const previewHeight = computed(() => Number(template.value?.canvas.height ?? 1440) * scale.value)
const backgroundColor = computed({
  get: () => String((template.value?.background as any)?.color || '#f5f5f5'),
  set: (value: string) => {
    if (!template.value) return
    template.value.background = { ...(template.value.background as any), color: value }
  },
})
const backgroundTexture = computed({
  get: () => String((template.value?.background as any)?.texture || 'none'),
  set: (value: string) => {
    if (!template.value) return
    template.value.background = { ...(template.value.background as any), texture: value }
  },
})
const textureIntensity = computed({
  get: () => Number((template.value?.background as any)?.textureIntensity ?? 0.12),
  set: (value: number) => {
    if (!template.value) return
    template.value.background = {
      ...(template.value.background as any),
      textureIntensity: Math.max(0, Math.min(0.45, Number(value) || 0)),
    }
  },
})
const textureScale = computed({
  get: () => Number((template.value?.background as any)?.textureScale ?? 1),
  set: (value: number) => {
    if (!template.value) return
    template.value.background = {
      ...(template.value.background as any),
      textureScale: Math.max(0.5, Math.min(4, Number(value) || 1)),
    }
  },
})
const previewBackgroundStyle = computed(() => backgroundTextureStyle(
  backgroundColor.value,
  backgroundTexture.value,
  textureIntensity.value,
  textureScale.value,
))
const adjectives = computed({
  get: () => ((template.value?.style as any)?.adjectives ?? []).join('、'),
  set: (value: string) => {
    if (!template.value) return
    template.value.style = {
      ...(template.value.style as any),
      adjectives: value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean).slice(0, 5),
    }
  },
})
const palette = computed({
  get: () => ((template.value?.style as any)?.palette ?? []).join(', '),
  set: (value: string) => {
    if (!template.value) return
    template.value.style = {
      ...(template.value.style as any),
      palette: value.split(/[,\s]+/).map((item) => item.trim()).filter(Boolean),
    }
  },
})

function layerBbox(layer: any): number[] {
  const value = layer?.bbox
  return Array.isArray(value) && value.length === 4 ? value.map(Number) : [0, 0, 0.2, 0.1]
}

function layerStyle(layer: any): any {
  if (!layer.style || typeof layer.style !== 'object') layer.style = {}
  return layer.style
}

function layerBoxStyle(layer: any) {
  const bbox = layerBbox(layer)
  return {
    left: `${bbox[0] * previewWidth.value}px`,
    top: `${bbox[1] * previewHeight.value}px`,
    width: `${Math.max(2, bbox[2] * previewWidth.value)}px`,
    height: `${Math.max(2, bbox[3] * previewHeight.value)}px`,
    zIndex: Number(layer.zIndex || 0),
    opacity: Number(layer.opacity ?? 1),
    transform: `rotate(${Number(layer.rotation || 0)}deg)`,
  }
}

function setLayer(layer: any, key: string, value: unknown) {
  layer[key] = value
}

function setLayerStyle(layer: any, key: string, value: unknown) {
  layerStyle(layer)[key] = value
}

function setLayerFont(layer: any, fontId: string) {
  layerStyle(layer).fontId = fontId
  layerStyle(layer).fontSelection = 'manual'
}

function setBbox(layer: any, index: number, value: string) {
  const bbox = [...layerBbox(layer)]
  bbox[index] = Number(value)
  layer.bbox = bbox
}

function setField(field: any, key: string, value: unknown) {
  field[key] = value
}

function setDecoration(item: any, key: string, value: unknown) {
  item[key] = value
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    template.value = await fetchPosterTemplate(templateId)
    selectedLayerId.value = String(layers.value[0]?.id ?? '')
  } catch (err) {
    error.value = err instanceof Error ? err.message : '模板加载失败。'
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!template.value || saving.value) return
  saving.value = true
  error.value = ''
  message.value = ''
  try {
    template.value = await updatePosterTemplate(templateId, template.value)
    message.value = '已保存'
  } catch (err) {
    error.value = err instanceof Error ? err.message : '保存失败。'
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="min-h-screen bg-paper text-ink">
    <header class="flex items-center justify-between border-b border-warm-300 px-6 py-4">
      <div class="flex items-center gap-4">
        <button class="btn-rect px-3 py-1.5 text-xs" @click="router.push('/studio')">返回工作室</button>
        <div>
          <p class="font-mono text-[10px] uppercase tracking-[0.18em] text-ink-faint">Template Editor</p>
          <h1 class="font-display text-xl">{{ template?.name || '编辑模板' }}</h1>
        </div>
      </div>
      <div class="flex items-center gap-3">
        <span v-if="message" class="text-xs text-sage">{{ message }}</span>
        <span v-if="error" class="max-w-md text-xs text-red-700">{{ error }}</span>
        <button class="btn-cta px-4 py-2 text-xs" :disabled="saving || loading" @click="save">
          {{ saving ? '保存中…' : '保存模板' }}
        </button>
      </div>
    </header>

    <p v-if="loading" class="p-10 text-center text-sm text-ink-faint">正在加载模板…</p>

    <main v-else-if="template" class="grid gap-6 p-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(380px,0.9fr)]">
      <section class="flex flex-col items-center gap-3">
        <div
          class="relative overflow-hidden border border-warm-300 shadow-sm"
          :style="{
            width: `${previewWidth}px`,
            height: `${previewHeight}px`,
            ...previewBackgroundStyle,
          }"
        >
          <div
            v-for="layer in orderedLayers"
            :key="layer.id"
            class="absolute cursor-pointer"
            :class="selectedLayerId === layer.id ? 'outline outline-2 outline-sage' : ''"
            :style="layerBoxStyle(layer)"
            @click="selectedLayerId = layer.id"
          >
            <div
              v-if="layer.type === 'text'"
              class="h-full w-full overflow-hidden whitespace-pre-line"
              :style="{
                fontSize: `${Number(layerStyle(layer).fontSize || 40) * scale}px`,
                fontWeight: Number(layerStyle(layer).fontWeight || 400),
                fontFamily: fontStack(String(layerStyle(layer).fontId || 'sans')),
                color: String(layerStyle(layer).color || '#222222'),
                textAlign: String(layerStyle(layer).textAlign || 'left') as 'left' | 'center' | 'right',
                writingMode: (layerStyle(layer).writingMode === 'vertical' ? 'vertical-rl' : 'horizontal-tb') as 'vertical-rl' | 'horizontal-tb',
                textOrientation: 'upright',
                lineHeight: 1.12,
              }"
            >
              {{ layer.defaultText || layer.bindTo || layer.role || '文字' }}
            </div>
            <div
              v-else-if="layer.type === 'image'"
              class="flex h-full w-full items-center justify-center border border-dashed border-ink/30 bg-white/20 text-[10px] text-ink-faint"
            >
              {{ layer.role || '图片' }}
            </div>
            <div
              v-else
              class="h-full w-full border border-dashed border-sage/50"
              :style="{
                background: String(layerStyle(layer).fill || layer.fill || '#ffffff'),
                borderRadius: `${Number(layerStyle(layer).radius || layer.radius || 0) * scale}px`,
              }"
            ></div>
          </div>
        </div>
        <p class="text-xs text-ink-faint">点击图层选中；坐标、尺寸、层级在右侧修改</p>
      </section>

      <aside class="space-y-5">
        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">基本信息</h2>
          <label class="mt-3 block text-xs text-ink-soft">
            模板名
            <input
              class="field-input mt-1"
              :value="template.name"
              @input="template.name = ($event.target as HTMLInputElement).value"
            />
          </label>
          <label class="mt-3 block text-xs text-ink-soft">
            风格形容词（最多 5 个，用顿号分隔）
            <input class="field-input mt-1" :value="adjectives" @input="adjectives = ($event.target as HTMLInputElement).value" />
          </label>
          <label class="mt-3 block text-xs text-ink-soft">
            风格分类
            <input
              class="field-input mt-1"
              :value="(template.style as any).category || ''"
              @input="template.style = { ...(template.style as any), category: ($event.target as HTMLInputElement).value }"
            />
          </label>
          <label class="mt-3 block text-xs text-ink-soft">
            调色板（用逗号分隔）
            <input class="field-input mt-1" :value="palette" @input="palette = ($event.target as HTMLInputElement).value" />
          </label>
          <label class="mt-3 flex items-center gap-3 text-xs text-ink-soft">
            背景色
            <input type="color" :value="backgroundColor" @input="backgroundColor = ($event.target as HTMLInputElement).value" />
            <input class="field-input flex-1" :value="backgroundColor" @input="backgroundColor = ($event.target as HTMLInputElement).value" />
          </label>
          <div class="mt-4 grid grid-cols-3 gap-2">
            <button
              v-for="texture in BACKGROUND_TEXTURES"
              :key="texture.id"
              type="button"
              class="border p-2 text-left text-[10px]"
              :class="backgroundTexture === texture.id ? 'border-ink bg-ink/5' : 'border-warm-300'"
              @click="backgroundTexture = texture.id"
            >
              <span
                class="mb-1 block h-8 border border-black/5"
                :style="backgroundTextureStyle(backgroundColor, texture.id, textureIntensity, textureScale)"
              ></span>
              {{ texture.label }}
            </button>
          </div>
          <label class="mt-3 block text-xs text-ink-soft">
            纹理强度 {{ Math.round(textureIntensity * 100) }}%
            <input
              class="mt-2 w-full"
              type="range"
              min="0"
              max="0.45"
              step="0.01"
              :value="textureIntensity"
              @input="textureIntensity = Number(($event.target as HTMLInputElement).value)"
            />
          </label>
          <label class="mt-2 block text-xs text-ink-soft">
            纹理尺度 {{ textureScale.toFixed(1) }}×
            <input
              class="mt-2 w-full"
              type="range"
              min="0.5"
              max="4"
              step="0.1"
              :value="textureScale"
              @input="textureScale = Number(($event.target as HTMLInputElement).value)"
            />
          </label>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <button class="flex w-full items-center justify-between" @click="showAdvanced = !showAdvanced">
            <h2 class="font-display text-lg">高级：生成提示词</h2>
            <span class="text-xs text-ink-faint">{{ showAdvanced ? '收起' : '展开' }}</span>
          </button>
          <label v-if="showAdvanced" class="mt-3 block text-xs text-ink-soft">
            留空时由文本模型按风格形容词与装饰意图自动生成；填写后覆盖整体画面描述。
            <textarea
              class="field-textarea mt-2 min-h-24"
              :value="template.generationPrompt || ''"
              @input="template.generationPrompt = ($event.target as HTMLTextAreaElement).value"
            ></textarea>
          </label>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">装饰意图</h2>
          <p v-if="!decorations.length" class="mt-2 text-xs text-ink-faint">暂无装饰槽位</p>
          <div v-for="item in decorations" :key="item.id" class="mt-3 grid grid-cols-[auto_1fr_1fr] gap-2">
            <span class="pt-2 font-mono text-[10px] text-ink-faint">{{ item.id }}</span>
            <label class="text-xs text-ink-soft">
              功能
              <input class="field-input mt-1" :value="item.function || ''" @input="setDecoration(item, 'function', ($event.target as HTMLInputElement).value)" />
            </label>
            <label class="text-xs text-ink-soft">
              类型
              <input class="field-input mt-1" :value="item.kind || ''" @input="setDecoration(item, 'kind', ($event.target as HTMLInputElement).value)" />
            </label>
          </div>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">图层</h2>
          <div class="mt-3 flex flex-wrap gap-2">
            <button
              v-for="layer in orderedLayers"
              :key="layer.id"
              class="border px-2 py-1 text-xs"
              :class="selectedLayerId === layer.id ? 'border-ink bg-ink text-paper' : 'border-warm-300'"
              @click="selectedLayerId = String(layer.id)"
            >
              {{ layer.role || layer.id }}
            </button>
          </div>

          <div v-if="selectedLayer" class="mt-4 space-y-3 border-t border-warm-300 pt-4">
            <div class="grid grid-cols-2 gap-2">
              <label class="text-xs text-ink-soft">
                类型
                <select class="field-input mt-1" :value="selectedLayer.type" @change="setLayer(selectedLayer, 'type', ($event.target as HTMLSelectElement).value)">
                  <option value="text">text</option>
                  <option value="image">image</option>
                  <option value="shape">shape</option>
                </select>
              </label>
              <label class="text-xs text-ink-soft">
                角色
                <input class="field-input mt-1" :value="selectedLayer.role || ''" @input="setLayer(selectedLayer, 'role', ($event.target as HTMLInputElement).value)" />
              </label>
              <label class="text-xs text-ink-soft">
                绑定字段
                <input class="field-input mt-1" :value="selectedLayer.bindTo || ''" @input="setLayer(selectedLayer, 'bindTo', ($event.target as HTMLInputElement).value)" />
              </label>
              <label class="text-xs text-ink-soft">
                层级 zIndex
                <input class="field-input mt-1" type="number" :value="selectedLayer.zIndex || 0" @input="setLayer(selectedLayer, 'zIndex', Number(($event.target as HTMLInputElement).value))" />
              </label>
              <label class="text-xs text-ink-soft">
                透明度
                <input class="field-input mt-1" type="number" step="0.05" min="0" max="1" :value="selectedLayer.opacity ?? 1" @input="setLayer(selectedLayer, 'opacity', Number(($event.target as HTMLInputElement).value))" />
              </label>
              <label class="text-xs text-ink-soft">
                旋转
                <input class="field-input mt-1" type="number" :value="selectedLayer.rotation || 0" @input="setLayer(selectedLayer, 'rotation', Number(($event.target as HTMLInputElement).value))" />
              </label>
            </div>
            <div class="grid grid-cols-4 gap-2">
              <label v-for="(label, index) in ['X', 'Y', '宽', '高']" :key="label" class="text-xs text-ink-soft">
                {{ label }}
                <input
                  class="field-input mt-1"
                  type="number"
                  step="0.005"
                  :value="layerBbox(selectedLayer)[index]"
                  @input="setBbox(selectedLayer, index, ($event.target as HTMLInputElement).value)"
                />
              </label>
            </div>
            <label v-if="selectedLayer.type === 'shape'" class="block text-xs text-ink-soft">
              填充颜色
              <input
                class="field-input mt-1"
                :value="String(layerStyle(selectedLayer).fill || selectedLayer.fill || '#ffffff')"
                @input="setLayerStyle(selectedLayer, 'fill', ($event.target as HTMLInputElement).value)"
              />
            </label>
            <template v-if="selectedLayer.type === 'text'">
              <label class="block text-xs text-ink-soft">
                默认文字
                <textarea class="field-textarea mt-1 min-h-16" :value="selectedLayer.defaultText || ''" @input="setLayer(selectedLayer, 'defaultText', ($event.target as HTMLTextAreaElement).value)"></textarea>
              </label>
              <label class="block text-xs text-ink-soft">
                字体
                <select
                  class="field-input mt-1"
                  :value="String(layerStyle(selectedLayer).fontId || 'sans')"
                  @change="setLayerFont(selectedLayer, ($event.target as HTMLSelectElement).value)"
                >
                  <optgroup v-for="group in FONT_GROUPS" :key="group.id" :label="group.label">
                    <option v-for="font in group.fonts" :key="`${group.id}-${font.id}`" :value="font.id">
                      {{ font.label }} · {{ font.description }}
                    </option>
                  </optgroup>
                </select>
              </label>
              <div class="grid grid-cols-2 gap-2">
                <label class="text-xs text-ink-soft">
                  字号
                  <input class="field-input mt-1" type="number" :value="layerStyle(selectedLayer).fontSize || 40" @input="setLayerStyle(selectedLayer, 'fontSize', Number(($event.target as HTMLInputElement).value))" />
                </label>
                <label class="text-xs text-ink-soft">
                  字重
                  <input class="field-input mt-1" type="number" step="100" :value="layerStyle(selectedLayer).fontWeight || 400" @input="setLayerStyle(selectedLayer, 'fontWeight', Number(($event.target as HTMLInputElement).value))" />
                </label>
                <label class="text-xs text-ink-soft">
                  颜色
                  <input class="field-input mt-1" :value="layerStyle(selectedLayer).color || '#222222'" @input="setLayerStyle(selectedLayer, 'color', ($event.target as HTMLInputElement).value)" />
                </label>
                <label class="text-xs text-ink-soft">
                  对齐
                  <select class="field-input mt-1" :value="layerStyle(selectedLayer).textAlign || 'left'" @change="setLayerStyle(selectedLayer, 'textAlign', ($event.target as HTMLSelectElement).value)">
                    <option value="left">left</option>
                    <option value="center">center</option>
                    <option value="right">right</option>
                  </select>
                </label>
              </div>
              <label class="block text-xs text-ink-soft">
                文字方向
                <select
                  class="field-input mt-1"
                  :value="String(layerStyle(selectedLayer).writingMode || 'horizontal')"
                  @change="setLayerStyle(selectedLayer, 'writingMode', ($event.target as HTMLSelectElement).value)"
                >
                  <option value="horizontal">横排</option>
                  <option value="vertical">中文竖排</option>
                </select>
              </label>
            </template>
          </div>
        </section>

        <section class="border border-warm-300 bg-white/40 p-4">
          <h2 class="font-display text-lg">字段</h2>
          <div v-for="field in fields" :key="field.key" class="mt-3 grid grid-cols-[auto_1fr_90px_90px] items-end gap-2">
            <span class="pb-2 font-mono text-[10px] text-ink-faint">{{ field.key }}</span>
            <label class="text-xs text-ink-soft">
              标签
              <input class="field-input mt-1" :value="field.label || ''" @input="setField(field, 'label', ($event.target as HTMLInputElement).value)" />
            </label>
            <label class="text-xs text-ink-soft">
              字数上限
              <input class="field-input mt-1" type="number" :value="field.maxChars || 0" @input="setField(field, 'maxChars', Number(($event.target as HTMLInputElement).value))" />
            </label>
            <label class="text-xs text-ink-soft">
              条数上限
              <input class="field-input mt-1" type="number" :value="field.maxItems || 0" @input="setField(field, 'maxItems', Number(($event.target as HTMLInputElement).value))" />
            </label>
          </div>
        </section>
      </aside>
    </main>
  </div>
</template>
