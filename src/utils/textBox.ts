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

function prepareTextMetrics(element: PosterElement) {
  const fontSize = Number(element.fontSize ?? 40)
  if (element.preferredFontSize === undefined && Number.isFinite(fontSize)) {
    element.preferredFontSize = Math.max(1, fontSize)
  }
  if (element.preferredLineHeight === undefined && Number.isFinite(Number(element.lineHeight))) {
    element.preferredLineHeight = Math.max(1, Number(element.lineHeight))
  }
  if (element.preferredLetterSpacing === undefined && Number.isFinite(Number(element.letterSpacing))) {
    element.preferredLetterSpacing = Number(element.letterSpacing)
  }
}

function applyFont(
  canvas: CanvasRenderingContext2D,
  element: PosterElement,
  fontSize: number,
) {
  canvas.font = `${element.fontWeight || 400} ${fontSize}px ${fontStack(element.fontFamily)}`
}

function measureCanvasLine(
  canvas: CanvasRenderingContext2D,
  text: string,
  letterSpacing: number,
) {
  const metrics = canvas.measureText(text || ' ')
  const glyphWidth = Math.max(
    metrics.width,
    metrics.actualBoundingBoxLeft + metrics.actualBoundingBoxRight,
  )
  return glyphWidth + Math.max(0, Array.from(text).length - 1) * letterSpacing
}

function wrapParagraph(
  paragraph: string,
  canvas: CanvasRenderingContext2D,
  element: PosterElement,
  fontSize: number,
  letterSpacing: number,
  boxWidth: number,
) {
  if (!paragraph) return ['']
  applyFont(canvas, element, fontSize)
  const tokens = paragraph.match(
    /[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z0-9]+(?:['’.-][A-Za-z0-9]+)*|\s+|./gu,
  ) || []
  const lines: string[] = []
  let current = ''

  for (const token of tokens) {
    if (/^\s+$/.test(token)) {
      if (!current) continue
      if (measureCanvasLine(canvas, current + token, letterSpacing) > boxWidth) {
        lines.push(current.replace(/\s+$/, ''))
        current = ''
      } else {
        current += token
      }
      continue
    }

    if (
      current
      && measureCanvasLine(canvas, current + token, letterSpacing) > boxWidth
    ) {
      lines.push(current.replace(/\s+$/, ''))
      current = token.replace(/^\s+/, '')
    } else {
      current += token
    }

    // A long Latin word may itself exceed the frame. Split it by code point
    // only after keeping the preceding words on their own line.
    while (
      Array.from(current).length > 1
      && measureCanvasLine(canvas, current, letterSpacing) > boxWidth
    ) {
      const characters = Array.from(current)
      let fitCount = 0
      for (let index = 1; index <= characters.length; index += 1) {
        const candidate = characters.slice(0, index).join('')
        if (index > 1 && measureCanvasLine(canvas, candidate, letterSpacing) > boxWidth) {
          break
        }
        fitCount = index
      }
      if (fitCount >= characters.length) break
      lines.push(characters.slice(0, fitCount).join('').replace(/\s+$/, ''))
      current = characters.slice(fitCount).join('').replace(/^\s+/, '')
    }
  }

  if (current || !lines.length) lines.push(current.replace(/\s+$/, ''))
  return lines
}

function wrapSourceContent(
  source: string,
  canvas: CanvasRenderingContext2D,
  element: PosterElement,
  fontSize: number,
  letterSpacing: number,
  boxWidth: number,
) {
  return source
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .flatMap((paragraph) => wrapParagraph(
      paragraph,
      canvas,
      element,
      fontSize,
      letterSpacing,
      boxWidth,
    ))
    .join('\n')
}

function measureVerticalColumnHeight(
  canvas: CanvasRenderingContext2D,
  text: string,
  fontSize: number,
  letterSpacing: number,
) {
  let height = 0
  for (const character of Array.from(text)) {
    if (height > 0) height += letterSpacing
    const metrics = canvas.measureText(character)
    height += Math.max(
      fontSize,
      (metrics.actualBoundingBoxAscent || fontSize * 0.8)
        + (metrics.actualBoundingBoxDescent || fontSize * 0.2),
    )
  }
  return height
}

function wrapVerticalSource(
  source: string,
  canvas: CanvasRenderingContext2D,
  element: PosterElement,
  fontSize: number,
  letterSpacing: number,
  boxHeight: number,
) {
  applyFont(canvas, element, fontSize)
  return source
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .flatMap((paragraph) => {
      if (!paragraph) return ['']
      const columns: string[] = []
      let current = ''
      for (const character of Array.from(paragraph)) {
        const candidate = current + character
        if (
          current
          && measureVerticalColumnHeight(
            canvas,
            candidate,
            fontSize,
            letterSpacing,
          ) > boxHeight
        ) {
          columns.push(current)
          current = character
        } else {
          current = candidate
        }
      }
      if (current || !columns.length) columns.push(current)
      return columns
    })
    .join('\n')
}

/**
 * Recover unwrapped copy for legacy works saved before sourceContent existed.
 * Only lines that nearly fill the frame are joined, so short deliberate line
 * breaks remain intact.
 */
function inferLegacySource(element: PosterElement) {
  const content = String(element.content || '')
  if (element.writingMode === 'vertical' || !content.includes('\n')) return content
  const canvas = measurementContext()
  if (!canvas) return content.replace(/\n+/g, ' ')
  const fontSize = Math.max(1, Number(
    element.preferredFontSize ?? element.fontSize ?? 40,
  ))
  const letterSpacing = Number(
    element.preferredLetterSpacing ?? element.letterSpacing ?? 0,
  )
  const boxWidth = Math.max(1, Number(element.width || 1))
  applyFont(canvas, element, fontSize)

  const lines = content.split('\n')
  const merged: string[] = []
  let current = lines[0] ?? ''
  for (let index = 1; index < lines.length; index += 1) {
    const next = lines[index] ?? ''
    const currentWidth = measureCanvasLine(canvas, current, letterSpacing)
    const completedSentence = /[。！？.!?;；:：]\s*$/.test(current)
    const softWrapped = currentWidth >= boxWidth * 0.72 && !completedSentence
    if (softWrapped) {
      const needsSpace = /[A-Za-z0-9]$/.test(current)
        && /^[A-Za-z0-9]/.test(next)
      current += `${needsSpace ? ' ' : ''}${next.replace(/^\s+/, '')}`
    } else {
      merged.push(current)
      current = next
    }
  }
  merged.push(current)
  return merged.join('\n')
}

export function textEditValue(element: PosterElement) {
  const source = element.sourceContent ?? inferLegacySource(element)
  return String(source || '')
}

export function prepareTextElement(element: PosterElement) {
  if (element.type !== 'text') return
  prepareTextMetrics(element)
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
  applyFont(canvas, element, fontSize)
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
    const glyphWidth = Math.max(
      metrics.width,
      metrics.actualBoundingBoxLeft + metrics.actualBoundingBoxRight,
    )
    return glyphWidth + Math.max(0, Array.from(line).length - 1) * spacing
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
  forceFit = false,
): TextBoxFit {
  prepareTextMetrics(element)
  const originalSize = Math.max(
    minimumFontSize,
    Number(element.preferredFontSize ?? element.fontSize ?? 40),
  )
  const originalLineHeight = Number(
    element.preferredLineHeight ?? element.lineHeight ?? originalSize * 1.18,
  )
  const originalSpacing = Number(
    element.letterSpacing ?? element.preferredLetterSpacing ?? 0,
  )
  const originalLineSpacings = (element.lineSpacings || []).map(Number)
  element.fontSize = originalSize
  element.lineHeight = originalLineHeight
  element.letterSpacing = originalSpacing
  let last = measure(
    element,
    originalSize,
    originalLineHeight,
    originalSpacing,
    originalLineSpacings,
  )
  if (element.preserveReferenceFontSize && !forceFit) {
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
  element.textFit = measure(
    element,
    minimumFontSize,
    minimumFontSize,
    0,
    element.lineSpacings || [],
  )
  return element.textFit
}

/**
 * Re-wrap raw copy at the current frame width, then fit within the frame.
 * Widening a box pulls previously wrapped text back together immediately;
 * narrowing wraps it live during pointer movement.
 */
export function reflowTextElementToBox(
  element: PosterElement,
  minimumFontSize = 4,
): TextBoxFit {
  if (element.type !== 'text') {
    throw new Error('reflowTextElementToBox only accepts text elements')
  }
  prepareTextMetrics(element)
  if (element.sourceContent === undefined) {
    element.sourceContent = inferLegacySource(element)
  }
  element.autoReflow = true

  const preferredSize = Math.max(
    minimumFontSize,
    Number(element.preferredFontSize ?? element.fontSize ?? 40),
  )
  const preferredLineHeight = Number(
    element.preferredLineHeight ?? element.lineHeight ?? preferredSize * 1.18,
  )
  const preferredSpacing = Number(
    element.preferredLetterSpacing ?? element.letterSpacing ?? 0,
  )
  const boxWidth = Math.max(1, Number(element.width || 1))
  const boxHeight = Math.max(1, Number(element.height || 1))
  const canvas = measurementContext()
  element.fontSize = preferredSize
  element.lineHeight = preferredLineHeight
  element.letterSpacing = preferredSpacing
  delete element.lineSpacings
  delete element.lineAlignments

  if (canvas) {
    const source = String(element.sourceContent || '')
    element.content = element.writingMode === 'vertical'
      ? wrapVerticalSource(
          source,
          canvas,
          element,
          preferredSize,
          preferredSpacing,
          boxHeight,
        )
      : wrapSourceContent(
          source,
          canvas,
          element,
          preferredSize,
          preferredSpacing,
          boxWidth,
        )
  }
  fitTextElementToBox(element, minimumFontSize, true)

  // If the preferred size had to shrink to satisfy the box height, re-wrap at
  // the final size so free characters move up instead of leaving stale rows.
  if (canvas && element.fontSize !== preferredSize) {
    const fittedSpacing = preferredSpacing * (element.fontSize / preferredSize)
    element.letterSpacing = fittedSpacing
    const source = String(element.sourceContent || '')
    element.content = element.writingMode === 'vertical'
      ? wrapVerticalSource(
          source,
          canvas,
          element,
          element.fontSize,
          fittedSpacing,
          boxHeight,
        )
      : wrapSourceContent(
          source,
          canvas,
          element,
          element.fontSize,
          fittedSpacing,
          boxWidth,
        )
    const fitted = measure(
      element,
      element.fontSize,
      Number(element.lineHeight || preferredLineHeight),
      fittedSpacing,
      [],
    )
    element.textFit = fitted
  }

  // Multi-line text keeps its normal spacing until the copy truly fits on
  // one line. Once it does, widening the frame expands letter spacing along
  // the text direction to keep the single line aligned with both frame edges.
  const lines = String(element.content || '').split('\n')
  let spacing = preferredSpacing
  if (canvas && lines.length === 1) {
    const line = lines[0] || ''
    const count = Array.from(line).length
    if (count > 1) {
      const natural = element.writingMode === 'vertical'
        ? measureVerticalColumnHeight(canvas, line, element.fontSize || preferredSize, 0)
        : measureCanvasLine(canvas, line, 0)
      const span = element.writingMode === 'vertical'
        ? Math.max(0, Number(element.height || 0))
        : Math.max(0, Number(element.width || 0))
      spacing = Math.max(0, (span - natural) / (count - 1))
    }
  }
  element.letterSpacing = spacing
  element.textFit = measure(
    element,
    Number(element.fontSize || preferredSize),
    Number(element.lineHeight || preferredLineHeight),
    spacing,
    [],
  )
  return element.textFit
}

export function normalizeTextElements(elements: PosterElement[]) {
  for (const element of elements) {
    if (element.type !== 'text') continue
    prepareTextMetrics(element)
    // Keep the generated initial layout untouched. Reflow starts only after
    // the user changes the content or geometry, so automatic line breaks
    // inserted by the generator are never mistaken for manual newlines.
    fitTextElementToBox(element)
  }
}
