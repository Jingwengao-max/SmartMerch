export interface PosterRoleOption {
  value: string
  label: string
}

export const POSTER_ROLE_OPTIONS: PosterRoleOption[] = [
  { value: 'title', label: '主标题' },
  { value: 'productName', label: '商品名' },
  { value: 'subtitle', label: '副标题' },
  { value: 'sellingPoint', label: '卖点' },
  { value: 'price', label: '价格' },
  { value: 'slogan', label: '品牌口号' },
  { value: 'footer', label: '底部说明' },
  { value: 'badge', label: '徽章' },
  { value: 'product', label: '商品主体' },
  { value: 'logo', label: '品牌/Logo' },
  { value: 'decoration', label: '装饰物' },
  { value: 'colorBlock', label: '色块' },
  { value: 'environmentBackground', label: '环境背景' },
  { value: 'geometricPattern', label: '几何图案' },
  { value: 'productSupport', label: '支撑/展示商品的物体' },
  { value: 'unknown', label: '未确定' },
]

const ALIASES: Record<string, string> = {
  colorblock: 'colorBlock',
  'color-block': 'colorBlock',
  'color_block': 'colorBlock',
  environmentbackground: 'environmentBackground',
  geometricpattern: 'geometricPattern',
  productsupport: 'productSupport',
}

export function normalizePosterRole(value: string | undefined) {
  const role = String(value || '').trim()
  return ALIASES[role.toLowerCase()] ?? role
}

export function posterRoleLabel(value: string | undefined) {
  const role = normalizePosterRole(value)
  return POSTER_ROLE_OPTIONS.find((item) => item.value === role)?.label || role || '未确定'
}
