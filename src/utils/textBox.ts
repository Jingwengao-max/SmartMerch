import { fontStack } from '@/data/fonts'
import type { PosterElement } from '@/services/posterApi'

export interface TextBoxFit {
  fits: boolean
  width: number
  height: number
  boxWidth: number
  boxHeight: number
  fontSize: number
  lineHeight: number
}

let context: CanvasRenderingContext2D | null = null

function measurementContext() {
  if (context) return context
  if (typeof document === 'undefined') return null
  context = document.createElement('canvas').getContext('2d')
  return context
}

function measure(
  element: PosterElement,
  fontSize: number,
  lineHeight: number,
  letterSpacing: number,
  lineSpacings: number[],
): TextBoxFit {
  const canvas = measurementContext()
  const boxWidth = Math.max(0, Number(element.width))
  const boxHeight = Math.max(0, Number(element.height))
  if (!canvas) {
    return {
      fits: true,
      width: 0,
      height: 0,
      boxWidth,
      boxHeight,
      fontSize,
      lineHeight,
    }
  }
  canvas.font = `${element.fontWeight || 400} ${fontSize}px ${fontStack(element.fontFamily)}`
  const lines = String(element.content || '').split('\n')
  if (element.writingMode === 'vertical') {
    const columnWidths: number[] = []
    let columnHeight = 0
    let maxHeight = 0
    for (const line of lines) {
      for (const character of line) {
        const metrics = canvas.measureText(character)
        const glyphWidth = metrics.actualBoundingBoxLeft + metrics.actualBoundingBoxRight
        const glyphHeight = Math.max(
          fontSize,
          (metrics.actualBoundingBoxAscent || fontSize * 0.8)
            + (metrics.actualBoundingBoxDescent || fontSize * 0.2),
        )
        const advance = glyphHeight + letterSpacing
        if (columnHeight > 0 && columnHeight + glyphHeight > boxHeight) {
          maxHeight = Math.max(maxHeight, columnHeight)
          columnHeight = 0
        }
        if (columnHeight === 0) columnWidths.push(0)
        columnWidths[columnWidths.length - 1] = Math.max(
          columnWidths[columnWidths.length - 1],
          glyphWidth,
        )
        columnHeight += advance
      }
      maxHeight = Math.max(maxHeight, columnHeight)
      columnHeight = 0
    }
    const gap = Math.max(fontSize, lineHeight)
    const width = columnWidths.reduce((sum, item) => sum + item, 0)
      + Math.max(0, columnWidths.length - 1) * gap
    return {
      fits: width <= boxWidth + 0.5 && maxHeight <= boxHeight + 0.5,
      width: Math.round(width * 1000) / 1000,
      height: Math.round(maxHeight * 1000) / 1000,
      boxWidth,
      boxHeight,
      fontSize,
      lineHeight,
    }
  }
  const lineMetrics = lines.map((line) => canvas.measureText(line || ' '))
  const widths = lines.map((line, index) => {
    if (element.lineAlignments?.[index] === 'justify' && line.length > 1) {
      return boxWidth
    }
    const spacing = lineSpacings[index] ?? letterSpacing
    const metrics = lineMetrics[index]
    const glyphWidth = metrics.actualBoundingBoxLeft + metrics.actualBoundingBoxRight
    return glyphWidth + Math.max(0, line.length - 1) * spacing
  })
  const glyphHeight = Math.max(
    fontSize,
    ...lineMetrics.map((metrics) => (
      (metrics.actualBoundingBoxAscent || fontSize * 0.8)
        + (metrics.actualBoundingBoxDescent || fontSize * 0.2)
    )),
  )
  const height = Math.max(
    glyphHeight,
    (lines.length - 1) * Math.max(fontSize, lineHeight) + glyphHeight,
  )
  const width = Math.max(0, ...widths)
  return {
    fits: width <= boxWidth + 0.5 && height <= boxHeight + 0.5,
    width: Math.round(width * 1000) / 1000,
    height: Math.round(height * 1000) / 1000,
    boxWidth,
    boxHeight,
    fontSize,
    lineHeight,
  }
}

export function fitTextElementToBox(
  element: PosterElement,
  minimumFontSize = 4,
): TextBoxFit {
  const originalSize = Math.max(minimumFontSize, Number(element.fontSize || 40))
  const originalLineHeight = Number(element.lineHeight || originalSize * 1.18)
  const originalSpacing = Number(element.letterSpacing || 0)
  const originalLineSpacings = (element.lineSpacings || []).map(Number)
  let last = measure(
    element,
    originalSize,
    originalLineHeight,
    originalSpacing,
    originalLineSpacings,
  )
  if (element.preserveReferenceFontSize) {
    element.textFit = last
    return last
  }
  if (last.fits) {
    element.textFit = last
    return last
  }
  for (let size = originalSize - 1; size >= minimumFontSize; size -= 1) {
    const ratio = size / originalSize
    const lineHeight = Math.max(size, Math.round(originalLineHeight * ratio))
    const spacing = originalSpacing * ratio
    const lineSpacings = originalLineSpacings.map((value) => Math.max(0, value * ratio))
    last = measure(element, size, lineHeight, spacing, lineSpacings)
    if (last.fits) {
      element.fontSize = size
      element.lineHeight = lineHeight
      element.letterSpacing = spacing
      if (originalLineSpacings.length) element.lineSpacings = lineSpacings
      element.textFit = last
      return last
    }
  }
  element.fontSize = minimumFontSize
  element.lineHeight = minimumFontSize
  element.letterSpacing = 0
  if (originalLineSpacings.length) {
    element.lineSpacings = originalLineSpacings.map(() => 0)
  }
  element.textFit = last
  return last
}

export function normalizeTextElements(elements: PosterElement[]) {
  for (const element of elements) {
    if (element.type === 'text') fitTextElementToBox(element)
  }
}
