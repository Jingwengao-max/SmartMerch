// Decode the response before exposing its URL. A 200 HTML error page or
// truncated PNG must not leave the editor showing a successful cutout.
export async function readCutoutPreview(
  url: string, signal: AbortSignal, onRetry?: () => void,
): Promise<{ blob: Blob; preview: string }> {
  for (let attempt = 0; ; attempt++) {
    signal.throwIfAborted()
    const timeout = AbortSignal.timeout(20_000)
    const requestSignal = AbortSignal.any([signal, timeout])
    try {
      const response = await fetch(url, {
        credentials: 'include', cache: 'no-store', signal: requestSignal,
      })
      if (!response.ok) throw new Error(`读取抠图失败（HTTP ${response.status}）`)
      const blob = await response.blob()
      if (!blob.size || blob.type !== 'image/png') throw new Error('服务器没有返回有效的 PNG 图片。')
      const preview = URL.createObjectURL(blob)
      try {
        const image = new Image()
        image.src = preview
        // Image decoding has no AbortSignal parameter. Stop it on timeout or replacement.
        const cancelDecode = () => { image.src = '' }
        requestSignal.addEventListener('abort', cancelDecode, { once: true })
        try {
          await image.decode()
        } finally {
          requestSignal.removeEventListener('abort', cancelDecode)
        }
        requestSignal.throwIfAborted()
        return { blob, preview }
      } catch (error) {
        URL.revokeObjectURL(preview)
        throw error
      }
    } catch (error) {
      signal.throwIfAborted()
      if (attempt > 0) {
        if (timeout.aborted) throw new Error('读取抠图超时，请重试。')
        if (error instanceof DOMException) throw new Error('抠图文件损坏或无法显示，请重试。')
        if (error instanceof TypeError) throw new Error('网络连接中断，无法读取抠图。')
        throw error
      }
      onRetry?.()
      await new Promise(resolve => window.setTimeout(resolve, 500))
    }
  }
}
