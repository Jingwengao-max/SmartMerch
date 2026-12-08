<script setup lang="ts">
import type { ShowcaseWork } from '@/data/works'

defineProps<{ work: ShowcaseWork }>()
</script>

<template>
  <figure class="group break-inside-avoid">
    <!-- 成品海报：按自然画幅完整展示，不裁切、不变形 -->
    <div class="relative overflow-hidden border border-warm-300">
      <img
        :src="work.image"
        :alt="work.title"
        :style="{ aspectRatio: work.ratio }"
        class="h-auto w-full object-cover"
        loading="lazy"
        draggable="false"
      />
    </div>

    <!-- 图版说明 -->
    <figcaption class="mt-4">
      <div class="flex items-baseline justify-between font-mono text-[10px] uppercase tracking-[0.18em] text-ink-faint">
        <span>Plate {{ String(work.id).padStart(3, '0') }}</span>
        <span>{{ work.style }}</span>
      </div>
      <p class="mt-1 text-sm text-ink-soft">{{ work.caption }}</p>
    </figcaption>
  </figure>
</template>
