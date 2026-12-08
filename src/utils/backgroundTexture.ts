import type { CSSProperties } from 'vue'

export interface BackgroundTextureOption {
  id: 'none' | 'paper' | 'linen' | 'concrete' | 'canvas' | 'grain'
  label: string
  description: string
}

export const BACKGROUND_TEXTURES: BackgroundTextureOption[] = [
  { id: 'none', label: '纯色', description: '完全平整的单色背景' },
  { id: 'paper', label: '纸张', description: '细腻的纤维与轻微起伏' },
  { id: 'linen', label: '亚麻', description: '柔和交错的织物纹路' },
  { id: 'concrete', label: '微水泥', description: '低对比的云雾颗粒' },
  { id: 'canvas', label: '帆布', description: '均匀、克制的编织纹理' },
  { id: 'grain', label: '细颗粒', description: '轻微胶片颗粒感' },
]

export function backgroundTextureStyle(
  color: string,
  texture: string | undefined,
  intensity = 0.12,
  scale = 1,
): CSSProperties {
  const amount = Math.max(0, Math.min(0.45, Number(intensity) || 0))
  const strength = Math.max(0, Math.min(0.38, amount * 0.8))
  const size = Math.max(0.5, Math.min(4, Number(scale) || 1))
  const light = `rgba(255,255,255,${strength * 0.42})`
  const dark = `rgba(35,31,28,${strength})`
  let backgroundImage = 'none'

  if (texture === 'paper') {
    backgroundImage = `radial-gradient(circle at 17% 22%, ${light} 0 0.6px, transparent 0.9px),
      radial-gradient(circle at 73% 61%, ${dark} 0 0.55px, transparent 0.9px)`
  } else if (texture === 'linen') {
    backgroundImage = `repeating-linear-gradient(18deg, ${dark} 0 1px, transparent 1px ${3.5 * size}px),
      repeating-linear-gradient(110deg, ${light} 0 1px, transparent 1px ${4.5 * size}px)`
  } else if (texture === 'concrete') {
    backgroundImage = `radial-gradient(circle at 23% 31%, ${dark} 0 7%, transparent 23%),
      radial-gradient(circle at 74% 67%, ${light} 0 9%, transparent 29%),
      radial-gradient(circle at 52% 12%, ${dark} 0 4%, transparent 18%)`
  } else if (texture === 'canvas') {
    backgroundImage = `repeating-linear-gradient(0deg, ${dark} 0 1px, transparent 1px ${2.5 * size}px),
      repeating-linear-gradient(90deg, ${light} 0 1px, transparent 1px ${2.5 * size}px)`
  } else if (texture === 'grain') {
    backgroundImage = `radial-gradient(circle at 31% 37%, ${dark} 0 0.7px, transparent 1px),
      radial-gradient(circle at 69% 71%, ${light} 0 0.8px, transparent 1px)`
  }

  return {
    backgroundColor: color,
    backgroundImage,
    backgroundSize: texture === 'paper' || texture === 'grain'
      ? `${5 * size}px ${5 * size}px`
      : undefined,
  }
}
