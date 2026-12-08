<script setup lang="ts">
import { computed } from 'vue'
import { showcaseWorks } from '@/data/works'
import WorkCard from '@/components/home/WorkCard.vue'
import BeforeAfterSlider from '@/components/home/BeforeAfterSlider.vue'

/**
 * 「制作前后」对比：仅当某件作品同时提供原始商品照片（before）时展示。
 * 当前素材只有成品海报、没有对应的原始照片，因此该区块自动隐藏；
 * 后续补充原图时，给对应作品添加 before 字段即可自动启用拖动对比。
 */
const comparison = computed<{ before: string; after: string } | null>(() => {
  const w = showcaseWorks.find((item) => item.before)
  return w?.before ? { before: w.before, after: w.image } : null
})
</script>

<template>
  <section id="works" class="px-6 py-24 md:px-10 md:py-40 lg:px-16">
    <div class="mb-16 flex flex-col gap-6 md:mb-24 md:flex-row md:items-end md:justify-between">
      <div>
        <p v-reveal class="font-mono text-xs uppercase tracking-[0.2em] text-ink-faint">
          Portfolio — 精选作品
        </p>
        <h2 v-reveal="60" class="mt-6 font-display text-5xl leading-none md:text-7xl">作品集</h2>
      </div>
      <p v-reveal="120" class="max-w-xs text-sm leading-relaxed text-ink-faint">
        同一件商品，也能拥有不同的气质与表达。
      </p>
    </div>

    <!-- 制作前后对比（仅在存在原始商品照片时展示） -->
    <div v-if="comparison" class="mb-20 grid grid-cols-12 items-center gap-10 md:mb-24">
      <div class="col-span-12 md:col-span-4">
        <p class="font-mono text-xs uppercase tracking-[0.2em] text-ink-faint">Fig. 01 — 制作前后</p>
        <h3 class="mt-6 font-display text-3xl leading-tight md:text-4xl">
          拖动查看，<br />一件商品的两种表达。
        </h3>
        <p class="mt-6 max-w-xs text-sm leading-loose text-ink-soft">
          从原始商品照片到 AI 生成的宣传海报，滑动分隔线，对比制作前后的差别。
        </p>
      </div>
      <div class="col-span-12 md:col-span-7 md:col-start-6">
        <BeforeAfterSlider :before="comparison.before" :after="comparison.after" />
      </div>
    </div>

    <div class="columns-1 gap-12 sm:columns-2 lg:columns-3 [&>*]:mb-16">
      <WorkCard v-for="w in showcaseWorks" :key="w.id" :work="w" v-reveal />
    </div>
  </section>
</template>
