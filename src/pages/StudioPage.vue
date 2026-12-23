<script setup lang="ts">
import { onMounted, onBeforeUnmount } from 'vue'
import { onBeforeRouteLeave, useRoute } from 'vue-router'
import { useStudio } from '@/composables/useStudio'
import { useWorks } from '@/composables/useWorks'
import StudioHeader from '@/components/studio/StudioHeader.vue'
import StageNav from '@/components/studio/StageNav.vue'
import CanvasStage from '@/components/studio/CanvasStage.vue'
import ControlPanel from '@/components/studio/ControlPanel.vue'

const route = useRoute()
const {
  state,
  setFile,
  reset,
  consumePendingOpenWork,
  loadSavedWork,
  selectDynamicTemplate,
  preserveStudio,
  consumeStudioResume,
  pendingGeneration,
  resumePendingGeneration,
} = useStudio()
const works = useWorks()

function onPaste(e: ClipboardEvent) {
  const item = Array.from(e.clipboardData?.items ?? []).find((i) => i.type.startsWith('image/'))
  const file = item?.getAsFile()
  if (file) setFile(file)
}

function onOnline() {
  if (pendingGeneration.value && !state.generating) void resumePendingGeneration()
}

onMounted(async () => {
  window.addEventListener('paste', onPaste)
  window.addEventListener('online', onOnline)
  const resume = consumeStudioResume()
  const pending = consumePendingOpenWork()
  if (pending) {
    reset()
    await loadSavedWork(pending)
  } else if (!resume) {
    const requestedTemplate = route.query.template
    const resumed = await resumePendingGeneration()
    if (!resumed) {
      reset()
      if (typeof requestedTemplate === 'string' && requestedTemplate) {
        await selectDynamicTemplate(requestedTemplate)
      }
    }
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('paste', onPaste)
  window.removeEventListener('online', onOnline)
})

// 有未保存修改时，离开工作室前确认。去模板编辑页属于临时离开，返回时恢复。
onBeforeRouteLeave((to) => {
  if (state.generated && state.editorDocument && works.isDirty.value) {
    if (!window.confirm('当前有未保存的修改，确定离开吗？')) return false
  }
  if (state.generating && !window.confirm('正在生成海报，离开后可返回查看进度。确定离开吗？')) return false
  works.cancelPendingSave()
  if (state.generating || to.name === 'template-editor') preserveStudio()
  return true
})
</script>

<template>
  <div class="flex min-h-screen flex-col bg-paper text-ink md:h-screen">
    <StudioHeader />
    <div class="flex flex-1 flex-col md:min-h-0 md:flex-row">
      <StageNav />
      <main class="min-h-0 min-w-0 flex-1">
        <CanvasStage />
      </main>
      <ControlPanel />
    </div>
  </div>
</template>
