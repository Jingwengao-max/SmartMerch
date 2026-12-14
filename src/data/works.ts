import showcase1 from '@/assets/images/works/showcase-1.png'
import showcase2 from '@/assets/images/works/showcase-2-magazine.png'
import showcase3 from '@/assets/images/works/showcase-3-retro.png'
import showcase4 from '@/assets/images/works/showcase-4-minimal.jpg'
import showcase5 from '@/assets/images/works/showcase-5-literary.jpg'
import showcase6 from '@/assets/images/works/showcase-6-retro-brown.png'
import showcase7 from '@/assets/images/works/showcase-7-texture.png'
import showcase8 from '@/assets/images/works/showcase-8.jpg'
import showcase9 from '@/assets/images/works/showcase-9.jpg'
import showcase10 from '@/assets/images/works/showcase-10.jpg'

export interface Work {
  id: number
  title: string
  en: string
  style: string
  bg: string // 海报底色
  fg: string // 海报文字/图形色
  shape: 'jar' | 'bottle' | 'cup' | 'box' | 'tube'
  ratio: string // 画幅比例，制造不规则节奏
  caption: string
}

/** 首页作品集展示的真实成品海报 */
export interface ShowcaseWork {
  id: number
  title: string // 图片 alt 与可访问性描述
  style: string // 图版风格标签
  ratio: string // 自然画幅比例，保证完整展示不变形
  caption: string // 图版说明
  image: string // 成品海报
  /** 可选：原始商品照片。补充后作品集将自动启用「制作前后」拖动对比。 */
  before?: string
}

/** 精选作品（示例数据，后续可替换为真实生成结果） */
export const works: Work[] = [
  {
    id: 1,
    title: '手工陶瓷',
    en: 'Handcrafted',
    style: '自然',
    bg: '#7b8a72',
    fg: '#f6f3ec',
    shape: 'jar',
    ratio: '3 / 4',
    caption: '手工陶瓷 · 自然风',
  },
  {
    id: 2,
    title: '冷萃咖啡',
    en: 'Cold Brew',
    style: '简约',
    bg: '#efe9de',
    fg: '#2b2723',
    shape: 'bottle',
    ratio: '4 / 5',
    caption: '冷萃咖啡 · 简约风',
  },
  {
    id: 3,
    title: '复古香皂',
    en: 'Vintage Soap',
    style: '复古',
    bg: '#a87e52',
    fg: '#f6f3ec',
    shape: 'box',
    ratio: '3 / 4',
    caption: '复古香皂 · 复古风',
  },
  {
    id: 4,
    title: '新春礼盒',
    en: 'Gift Box',
    style: '节日',
    bg: '#c08b62',
    fg: '#fff8ee',
    shape: 'box',
    ratio: '1 / 1',
    caption: '新春礼盒 · 节日风',
  },
  {
    id: 5,
    title: '简约水杯',
    en: 'Minimal Cup',
    style: '简约',
    bg: '#d6cec0',
    fg: '#2b2723',
    shape: 'cup',
    ratio: '4 / 5',
    caption: '简约水杯 · 简约风',
  },
]

/** 首页作品集：使用 SmartMerch 实际生成的海报（真实成品） */
export const showcaseWorks: ShowcaseWork[] = [
  {
    id: 1,
    title: '蓝色主调商品海报',
    style: '蓝调',
    ratio: '537 / 807',
    caption: '蓝色主调 · 商品海报',
    image: showcase1,
  },
  {
    id: 2,
    title: '杂志式编排商品海报',
    style: '杂志',
    ratio: '3 / 4',
    caption: '杂志编排 · 商品海报',
    image: showcase2,
  },
  {
    id: 3,
    title: '复古暖调商品海报',
    style: '复古',
    ratio: '3 / 4',
    caption: '复古暖调 · 商品海报',
    image: showcase3,
  },
  {
    id: 4,
    title: '简约商品海报',
    style: '简约',
    ratio: '3 / 4',
    caption: '简约格调 · 商品海报',
    image: showcase4,
  },
  {
    id: 5,
    title: '文艺刊物海报',
    style: '文艺',
    ratio: '3 / 5',
    caption: '文艺刊物 · 商品海报',
    image: showcase5,
  },
  {
    id: 6,
    title: '复古棕调商品海报',
    style: '复古棕',
    ratio: '3 / 4',
    caption: '复古棕调 · 商品海报',
    image: showcase6,
  },
  {
    id: 7,
    title: '质感商品海报',
    style: '质感',
    ratio: '3 / 4',
    caption: '质感格调 · 商品海报',
    image: showcase7,
  },
  {
    id: 8,
    title: '水墨商品海报',
    style: '水墨',
    ratio: '590 / 836',
    caption: '水墨格调 · 商品海报',
    image: showcase8,
  },
  {
    id: 9,
    title: '红调商品海报',
    style: '红调',
    ratio: '1280 / 1811',
    caption: '红色主调 · 商品海报',
    image: showcase9,
  },
  {
    id: 10,
    title: '清新商品海报',
    style: '清新',
    ratio: '850 / 1200',
    caption: '清新格调 · 商品海报',
    image: showcase10,
  },
]
