<script setup lang="ts">
import { useStudio } from '@/composables/useStudio'
import { useStudioDraft } from '@/composables/useStudioDraft'
const { saveStatus } = useStudioDraft()
const { step } = useStudio()
</script>

<template>
  <header class="flex h-16 shrink-0 items-center justify-between border-b border-warm-300 px-6">
    <RouterLink to="/" class="btn-link text-sm">← 返回</RouterLink>

    <div class="text-center">
      <p class="font-display text-lg leading-tight">SMARTMERCH STUDIO</p>
      <p class="font-mono text-[10px] uppercase tracking-[0.18em] text-ink-faint">{{ saveStatus }}</p>
    </div>

    <div class="flex items-center gap-4">
      <RouterLink to="/template-import" class="btn-link text-xs">解析参考海报</RouterLink>
      <p class="font-mono text-[11px] uppercase tracking-[0.18em] text-ink-faint">
        Step {{ step + 1 }} / 4
      </p>
    </div>
  </header>
</template>
