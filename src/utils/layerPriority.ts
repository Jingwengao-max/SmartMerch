import { normalizePosterRole } from '@/data/posterRoles'

interface PriorityLayer {
  type?: string
  role?: string
  roleCandidate?: string
  zIndex?: number
}

const TEXT_ROLES = new Set([
  'title',
  'herotitle',
  'subtitle',
  'productname',
  'sellingpoint',
  'price',
  'slogan',
  'footer',
  'badge',
  'intro',
  'year',
  'logo',
])

export function layerPriority(layer: PriorityLayer) {
  const role = normalizePosterRole(layer.roleCandidate || layer.role || '').toLowerCase()
  if (String(layer.type || '').toLowerCase() === 'text' || TEXT_ROLES.has(role)) return 0
  if (role === 'product') return 1
  if (role === 'decoration') return 2
  // Color blocks and geometric patterns are background-level shapes.
  return 3
}

export function applyLayerPriority<T extends PriorityLayer>(layers: T[]): T[] {
  const ordered = layers
    .map((layer, index) => ({ layer, index }))
    .sort((a, b) => (
      layerPriority(a.layer) - layerPriority(b.layer)
      || Number(b.layer.zIndex || 0) - Number(a.layer.zIndex || 0)
      || a.index - b.index
    ))
    .map(({ layer }) => layer)
  ordered.forEach((layer, index) => {
    layer.zIndex = ordered.length - index
  })
  return ordered
}
