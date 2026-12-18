<script setup lang="ts">
import croissantOriginal from '@/assets/images/process/croissant-original.webp'
import croissantPoster from '@/assets/images/process/croissant-poster.webp'

/**
 * 02 号「理解商品」的色板标注 —— 从 croissant-original.webp 真实提取的主色（浅 → 深）。
 * 不做随机配色：这些值来自对原始照片的 median-cut 色彩量化，保证「色板来自原图」。
 */
const palette = [
  { hex: '#ddb98c' },
  { hex: '#d1a069' },
  { hex: '#c98445' },
  { hex: '#ab6431' },
  { hex: '#804624' },
]
</script>

<template>
  <section id="process" class="border-t border-warm-300 px-6 py-24 md:px-10 md:py-40 lg:px-16">
    <!-- 标题 -->
    <div class="mb-16 md:mb-24">
      <p v-reveal class="font-mono text-xs uppercase tracking-[0.2em] text-ink-faint">
        The Creative Process
      </p>
      <h2 v-reveal="60" class="mt-6 max-w-2xl font-display text-4xl leading-tight md:text-5xl">
        从一张照片，<br />到一件完整的视觉作品。
      </h2>
    </div>

    <!-- 三个阶段 -->
    <div class="grid grid-cols-1 gap-14 md:grid-cols-3 md:gap-10">
      <!-- 01 上传 -->
      <article v-reveal class="flex flex-col">
        <div
          class="flex items-baseline justify-between border-t border-warm-300 pt-4 font-mono text-[11px] uppercase tracking-[0.2em] text-ink-faint"
        >
          <span>01</span>
          <span>Upload</span>
        </div>
        <figure class="mt-6 overflow-hidden">
          <img
            :src="croissantOriginal"
            alt="新鲜出炉的金黄牛角包原始商品照片"
            class="aspect-[3/4] w-full object-cover"
          />
        </figure>
        <p class="mt-3 font-mono text-[10px] uppercase tracking-[0.2em] text-ink-faint">
          RAW · 商品原图。
        </p>
        <h3 class="mt-5 font-display text-2xl leading-snug">一张照片，开启创作。</h3>
        <p class="mt-2 max-w-xs text-sm leading-relaxed text-ink-soft">保留原始照片的自然光影与摄影质感。</p>
      </article>

      <!-- 02 理解 -->
      <article v-reveal="80" class="flex flex-col">
        <div
          class="flex items-baseline justify-between border-t border-warm-300 pt-4 font-mono text-[11px] uppercase tracking-[0.2em] text-ink-faint"
        >
          <span>02</span>
          <span>Interpret</span>
        </div>
        <figure class="relative mt-6 aspect-[3/4] overflow-hidden">
          <img
            :src="croissantOriginal"
            alt="金黄牛角包，叠加主体识别与主色提取标注"
            class="absolute inset-0 h-full w-full object-cover"
          />
          <div class="pointer-events-none absolute inset-0">
            <!-- 主体识别框（细线 + 暖色角标） -->
            <div class="subject-frame">
              <span class="subject-corner corner-tl"></span>
              <span class="subject-corner corner-tr"></span>
              <span class="subject-corner corner-bl"></span>
              <span class="subject-corner corner-br"></span>
              <span class="subject-tag">Subject · 牛角包</span>
            </div>
            <!-- 构图参考细线 -->
            <span class="guide guide-h"></span>
            <span class="guide guide-v"></span>
            <!-- 暖色标注 -->
            <span class="warm-tag">Caramel · 金黄焦糖色</span>
            <!-- 主色提取色板 -->
            <div class="palette">
              <div class="palette-head">
                <span class="palette-label">Palette · 主色提取</span>
                <span class="texture-label">Texture · 酥脆层次</span>
              </div>
              <div class="palette-row">
                <div v-for="c in palette" :key="c.hex" class="swatch">
                  <span class="swatch-chip" :style="{ backgroundColor: c.hex }"></span>
                  <span class="swatch-hex">{{ c.hex.toUpperCase() }}</span>
                </div>
              </div>
            </div>
          </div>
        </figure>
        <h3 class="mt-5 font-display text-2xl leading-snug">理解商品，寻找视觉方向。</h3>
        <p class="mt-2 max-w-xs text-sm leading-relaxed text-ink-soft">从照片中提取真实色彩，勾勒属于它的视觉方向。</p>
      </article>

      <!-- 03 完成 -->
      <article v-reveal="160" class="flex flex-col">
        <div
          class="flex items-baseline justify-between border-t border-warm-300 pt-4 font-mono text-[11px] uppercase tracking-[0.2em] text-ink-faint"
        >
          <span>03</span>
          <span>Create</span>
        </div>
        <figure class="relative mt-6 mb-3">
          <!-- 图层堆叠：海报背后的轻微错位暖色薄边 -->
          <div class="absolute inset-0 translate-x-3 translate-y-3 border border-umber/40"></div>
          <div class="absolute inset-0 translate-x-6 translate-y-6 border border-clay/25"></div>
          <img
            :src="croissantPoster"
            alt="现烤金黄牛角包的完整宣传海报"
            class="relative aspect-[3/4] w-full object-contain"
          />
        </figure>
        <p class="mt-4 font-mono text-[10px] uppercase tracking-[0.2em] text-ink-faint">
          商品 · 文字 · 背景 · 装饰 —— 分层，可编辑。
        </p>
        <h3 class="mt-5 font-display text-2xl leading-snug">让创意成为可编辑的作品。</h3>
        <p class="mt-2 max-w-xs text-sm leading-relaxed text-ink-soft">每个元素独立分层，随时调整，直到满意。</p>
      </article>
    </div>
  </section>
</template>

<style scoped>
/* ── 02 号「理解商品」的商品分析叠加层 ───────────────────────────
   设计师式标注：细线、主体识别框、mono 小字与少量暖色标注，
   而非软件后台或数据面板。所有暖色均取自原图提取色板。 */

.subject-frame {
  position: absolute;
  left: 20%;
  right: 20%;
  top: 20%;
  bottom: 18%;
  border: 1px solid rgba(246, 243, 236, 0.55);
}

.subject-corner {
  position: absolute;
  width: 13px;
  height: 13px;
  border: 0 solid #d1a069;
}
.corner-tl { top: -1px; left: -1px; border-top-width: 2px; border-left-width: 2px; }
.corner-tr { top: -1px; right: -1px; border-top-width: 2px; border-right-width: 2px; }
.corner-bl { bottom: -1px; left: -1px; border-bottom-width: 2px; border-left-width: 2px; }
.corner-br { bottom: -1px; right: -1px; border-bottom-width: 2px; border-right-width: 2px; }

.subject-tag {
  position: absolute;
  top: -1.9rem;
  left: -1px;
  font-family: var(--font-mono);
  font-size: 0.6rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: rgba(246, 243, 236, 0.9);
}

.guide {
  position: absolute;
  background: rgba(246, 243, 236, 0.22);
}
.guide-h { left: 0; right: 0; top: 42%; height: 1px; }
.guide-v { top: 0; bottom: 0; left: 50%; width: 1px; }

.warm-tag {
  position: absolute;
  right: 12px;
  top: 20px;
  font-family: var(--font-mono);
  font-size: 0.6rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #ddb98c;
  background: rgba(84, 55, 34, 0.72);
  padding: 0.35rem 0.6rem;
}

.palette {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 1rem 0.9rem 0.8rem;
  background: linear-gradient(to top, rgba(84, 55, 34, 0.5), rgba(84, 55, 34, 0));
}
.palette-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.5rem;
  margin-bottom: 0.45rem;
}
.palette-label {
  font-family: var(--font-mono);
  font-size: 0.55rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: rgba(246, 243, 236, 0.75);
}
.texture-label {
  font-family: var(--font-mono);
  font-size: 0.55rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: #ddb98c;
}
.palette-row {
  display: flex;
  gap: 0.35rem;
}
.swatch {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 0.28rem;
}
.swatch-chip {
  height: 20px;
  border: 1px solid rgba(246, 243, 236, 0.55);
}
.swatch-hex {
  font-family: var(--font-mono);
  font-size: 0.5rem;
  letter-spacing: 0.03em;
  color: rgba(246, 243, 236, 0.8);
}
</style>
