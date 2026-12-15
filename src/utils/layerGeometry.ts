export type ResizeDirection = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'
export type LayerBox = [number, number, number, number]

type ResizeRotatedBoxOptions = {
  box: LayerBox
  direction: ResizeDirection
  localDeltaX: number
  localDeltaY: number
  rotation: number
  minWidth: number
  minHeight: number
  centerBounds: { width: number; height: number }
  coordinateScale?: { x: number; y: number }
}

/**
 * Resizes in the layer's local coordinate system while keeping the opposite
 * edge or corner fixed in canvas coordinates. Only the layer center is kept
 * inside the canvas so rotated objects may bleed over an edge without jumping.
 */
export function resizeRotatedBox({
  box,
  direction,
  localDeltaX,
  localDeltaY,
  rotation,
  minWidth,
  minHeight,
  centerBounds,
  coordinateScale = { x: 1, y: 1 },
}: ResizeRotatedBoxOptions): LayerBox {
  const [originX, originY, originWidth, originHeight] = box
  const movesWest = direction.includes('w')
  const movesEast = direction.includes('e')
  const movesNorth = direction.includes('n')
  const movesSouth = direction.includes('s')

  let left = -originWidth / 2
  let right = originWidth / 2
  let top = -originHeight / 2
  let bottom = originHeight / 2

  const width = movesWest
    ? Math.max(minWidth, originWidth - localDeltaX)
    : movesEast
      ? Math.max(minWidth, originWidth + localDeltaX)
      : originWidth
  const height = movesNorth
    ? Math.max(minHeight, originHeight - localDeltaY)
    : movesSouth
      ? Math.max(minHeight, originHeight + localDeltaY)
      : originHeight

  if (movesWest) left = right - width
  if (movesEast) right = left + width
  if (movesNorth) top = bottom - height
  if (movesSouth) bottom = top + height

  const localCenterX = (left + right) / 2
  const localCenterY = (top + bottom) / 2
  const angle = rotation * Math.PI / 180
  const cosine = Math.cos(angle)
  const sine = Math.sin(angle)
  const originCenterX = originX + originWidth / 2
  const originCenterY = originY + originHeight / 2
  const localOffsetX = localCenterX * coordinateScale.x
  const localOffsetY = localCenterY * coordinateScale.y
  const centerX = Math.max(
    0,
    Math.min(
      centerBounds.width,
      originCenterX + (
        localOffsetX * cosine - localOffsetY * sine
      ) / coordinateScale.x,
    ),
  )
  const centerY = Math.max(
    0,
    Math.min(
      centerBounds.height,
      originCenterY + (
        localOffsetX * sine + localOffsetY * cosine
      ) / coordinateScale.y,
    ),
  )

  return [
    centerX - width / 2,
    centerY - height / 2,
    width,
    height,
  ]
}
