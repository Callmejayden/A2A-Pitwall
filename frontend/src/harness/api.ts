const BRIDGE_UNAVAILABLE = 'The local harness bridge is unavailable.'
const BRIDGE_UNAVAILABLE_STATUSES = new Set([404, 502, 503, 504])

export function extractErrorDetail(data: unknown): string | null {
  if (!data || typeof data !== 'object' || !('detail' in data)) return null
  const { detail } = data as { detail?: unknown }
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0]
    if (first && typeof first === 'object') {
      const record = first as { loc?: unknown; msg?: unknown }
      const msg = typeof record.msg === 'string' ? record.msg.trim() : ''
      const loc = Array.isArray(record.loc)
        ? record.loc
            .filter((part): part is string | number => typeof part === 'string' || typeof part === 'number')
            .filter((part, index) => !(index === 0 && (part === 'body' || part === 'query' || part === 'path')))
            .join('.')
        : ''
      if (loc && msg) return `${loc}: ${msg}`
      if (msg) return msg
    }
  }
  return null
}

export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options).catch((error: unknown) => {
    if (options?.signal?.aborted) throw error
    throw new Error(BRIDGE_UNAVAILABLE)
  })
  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('content-type')
  if (!contentType?.includes('application/json')) {
    if (BRIDGE_UNAVAILABLE_STATUSES.has(response.status) || response.ok) {
      throw new Error(BRIDGE_UNAVAILABLE)
    }
    throw new Error(`HTTP ${response.status}`)
  }
  let data: unknown
  try {
    data = await response.json()
  } catch {
    if (BRIDGE_UNAVAILABLE_STATUSES.has(response.status)) {
      throw new Error(BRIDGE_UNAVAILABLE)
    }
    throw new Error(response.ok ? 'The local harness bridge returned an invalid response.' : `HTTP ${response.status}`)
  }
  if (!response.ok) {
    const detail = extractErrorDetail(data)
    throw new Error(detail ?? (response.status === 422 ? 'Check the model tag and field lengths.' : `HTTP ${response.status}`))
  }
  if (!data || typeof data !== 'object') {
    throw new Error('The local harness bridge returned an unexpected response.')
  }
  return data as T
}

export function jsonRequest(method: 'PUT' | 'POST', body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}
