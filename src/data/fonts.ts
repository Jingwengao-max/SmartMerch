export interface FontOption {
  id: string
  label: string
  description: string
  category: 'handwriting' | 'sans' | 'serif' | 'editorial' | 'display' | 'calligraphy'
  stack: string
}

export const FONT_OPTIONS: FontOption[] = [
  {
    id: 'wenkai',
    label: '霞鹜文楷',
    description: '亲和、人文，适合食品与生活方式品牌',
    category: 'handwriting',
    stack: '"LXGW WenKai", "Noto Sans SC", serif',
  },
  {
    id: 'sans',
    label: '思源黑体',
    description: '清晰、现代，适合信息型海报与正文',
    category: 'sans',
    stack: '"Noto Sans SC", "Microsoft YaHei", sans-serif',
  },
  {
    id: 'serif',
    label: '思源宋体',
    description: '克制、正式，适合杂志感和精品商品',
    category: 'serif',
    stack: '"Noto Serif SC", "Songti SC", serif',
  },
  {
    id: 'xiaowei',
    label: '站酷小薇',
    description: '纤细、有编辑感的标题字体',
    category: 'editorial',
    stack: '"ZCOOL XiaoWei", "Noto Serif SC", serif',
  },
  {
    id: 'kuaile',
    label: '站酷快乐体',
    description: '轻松、活泼，适合零食、活动与节日海报',
    category: 'display',
    stack: '"ZCOOL KuaiLe", "Noto Sans SC", sans-serif',
  },
  {
    id: 'qingke',
    label: '站酷庆科黄油体',
    description: '厚重、复古，适合大标题和促销信息',
    category: 'display',
    stack: '"ZCOOL QingKe HuangYou", "Noto Sans SC", sans-serif',
  },
  {
    id: 'brush',
    label: '马善政毛笔楷书',
    description: '毛笔书写感，适合东方、传统与节庆主题',
    category: 'calligraphy',
    stack: '"Ma Shan Zheng", "STKaiti", serif',
  },
  {
    id: 'hand',
    label: '龙藏体',
    description: '随性手写感，适合个性化短标题',
    category: 'handwriting',
    stack: '"Long Cang", "LXGW WenKai", serif',
  },
  {
    id: 'liu_jian_mao_cao',
    label: '刘建毛草',
    description: '奔放毛草书，适合强烈的中国风标题',
    category: 'calligraphy',
    stack: '"Liu Jian Mao Cao", "Ma Shan Zheng", serif',
  },
  {
    id: 'zhi_mang_xing',
    label: '志莽行书',
    description: '速度感明显的行书，适合艺术和文化主题',
    category: 'handwriting',
    stack: '"Zhi Mang Xing", "Long Cang", serif',
  },
  {
    id: 'neo_xihei',
    label: '霞鹜新晰黑',
    description: '现代、干净、结构清楚，适合科技和说明型标题',
    category: 'sans',
    stack: '"LXGW Neo XiHei", "Noto Sans SC", sans-serif',
  },
  {
    id: 'neo_zhisong',
    label: '霞鹜新致宋',
    description: '精细的新宋体，适合正式、文化和精品内容',
    category: 'serif',
    stack: '"LXGW Neo ZhiSong", "Noto Serif SC", serif',
  },
  {
    id: 'heart_serif',
    label: '霞鹜铭心宋',
    description: '高对比装饰宋体，适合奢华和高级美妆标题',
    category: 'editorial',
    stack: '"LXGW Heart Serif", "Noto Serif SC", serif',
  },
  {
    id: 'clear_gothic',
    label: '霞鹜晰黑',
    description: '理性、清晰的黑体，适合科技与信息界面',
    category: 'sans',
    stack: '"LXGW Clear Gothic", "Noto Sans SC", sans-serif',
  },
  {
    id: 'gothic_975',
    label: '霞鹜975黑体',
    description: '紧凑有力的现代黑体，适合科技和促销标题',
    category: 'sans',
    stack: '"LXGW 975 Gothic SC", "Noto Sans SC", sans-serif',
  },
  {
    id: 'zhen_kai',
    label: '霞鹜臻楷',
    description: '规整雅致的楷体，适合正式和文化类标题',
    category: 'calligraphy',
    stack: '"LXGW ZhenKai", "Noto Serif SC", serif',
  },
  {
    id: 'smiley',
    label: '得意黑',
    description: '窄斜、有速度感，适合潮流科技和活动标题',
    category: 'display',
    stack: '"Smiley Sans", "Noto Sans SC", sans-serif',
  },
]

export interface FontGroup {
  id: string
  label: string
  fonts: FontOption[]
}

const GROUP_DEFINITIONS: Array<{ id: string; label: string; ids: string[] }> = [
  { id: 'minimal', label: '极简高级', ids: ['sans', 'neo_zhisong', 'wenkai'] },
  { id: 'luxury', label: '花哨奢华', ids: ['heart_serif', 'xiaowei', 'qingke'] },
  { id: 'chinese', label: '中国风', ids: ['brush', 'hand', 'liu_jian_mao_cao'] },
  { id: 'tech', label: '科技风', ids: ['smiley', 'clear_gothic', 'gothic_975'] },
  { id: 'formal', label: '正式风', ids: ['serif', 'neo_xihei', 'zhen_kai'] },
  { id: 'expressive', label: '个性手写', ids: ['kuaile', 'zhi_mang_xing'] },
]

export const FONT_GROUPS: FontGroup[] = GROUP_DEFINITIONS.map((group) => ({
  id: group.id,
  label: group.label,
  fonts: group.ids
    .map((id) => FONT_OPTIONS.find((font) => font.id === id))
    .filter((font): font is FontOption => Boolean(font)),
}))

const FONT_ALIASES: Record<string, string> = {
  hei: 'sans',
}

export function resolveFontId(fontFamily?: string) {
  const candidate = fontFamily || 'wenkai'
  if (FONT_OPTIONS.some((font) => font.id === candidate)) return candidate
  return FONT_ALIASES[candidate] ?? 'wenkai'
}

export function fontStack(fontFamily?: string) {
  const fontId = resolveFontId(fontFamily)
  return FONT_OPTIONS.find((font) => font.id === fontId)?.stack ?? FONT_OPTIONS[0].stack
}
