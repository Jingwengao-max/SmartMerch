let copiedLayer: unknown = null
let copyCounter = 0

function cloneValue<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function copyLayer<T>(layer: T | null) {
  copiedLayer = layer ? cloneValue(layer) : null
}

export function pasteLayer<T extends { id: string }>(prefix: string): T | null {
  if (!copiedLayer) return null
  const layer = cloneValue(copiedLayer) as T
  copyCounter += 1
  layer.id = `${prefix}-copy-${Date.now()}-${copyCounter}`
  return layer
}

export function hasCopiedLayer() {
  return copiedLayer !== null
}
