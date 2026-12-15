const HEX_COLOR = /^#[0-9a-f]{6}$/i

function rgb(value: string) {
  if (!HEX_COLOR.test(value)) return null
  return [
    Number.parseInt(value.slice(1, 3), 16),
    Number.parseInt(value.slice(3, 5), 16),
    Number.parseInt(value.slice(5, 7), 16),
  ] as const
}

export function colorDistance(first: string, second: string) {
  const left = rgb(first)
  const right = rgb(second)
  if (!left || !right) return 0
  return Math.hypot(
    left[0] - right[0],
    left[1] - right[1],
    left[2] - right[2],
  )
}

export function referenceProductColor(
  style: Record<string, unknown> | undefined,
  background: string,
) {
  const preferred = String(style?.productColor || '')
  if (HEX_COLOR.test(preferred) && colorDistance(preferred, background) >= 28) {
    return preferred
  }
  const palette = Array.isArray(style?.palette)
    ? style.palette.map(String).filter((item) => HEX_COLOR.test(item))
    : []
  const contrasting = palette.sort(
    (left, right) => colorDistance(right, background) - colorDistance(left, background),
  )[0]
  return contrasting && colorDistance(contrasting, background) >= 28
    ? contrasting
    : preferred || '#888888'
}
