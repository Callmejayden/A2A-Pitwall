export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options).catch((error: unknown) => {
    if (options?.signal?.aborted) throw error
    throw new Error('The local harness bridge is unavailable.')
  })
  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('content-type')
  if (!contentType?.includes('application/json')) {
    throw new Error('The local harness bridge is unavailable.')
  }
  const data = await response.json()
  if (!response.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the model tag and field lengths.')
  }
  return data as T
}

export function jsonRequest(method: 'PUT' | 'POST', body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}
