import { useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { request } from './api'

export function ModelCatalog({ onChoose, disabled }: {
  onChoose: (tag: string) => void
  disabled: boolean
}) {
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState<{ revision: number; tags: string[]; error: string } | null>(null)
  const loading = result?.revision !== revision

  useEffect(() => {
    const controller = new AbortController()
    void request<{ models?: unknown }>('/api/ollama/models', { signal: controller.signal, cache: 'no-store' })
      .then(({ models }) => {
        const tags = Array.isArray(models) ? models.filter((item): item is string => typeof item === 'string') : []
        if (!controller.signal.aborted) setResult({ revision, tags, error: '' })
      }).catch((error: unknown) => {
        if (!controller.signal.aborted) setResult({
          revision, tags: [], error: error instanceof Error ? error.message : 'Could not list installed models.',
        })
      })
    return () => controller.abort()
  }, [revision])

  return (
    <div className="model-catalog">
      <div className="model-catalog-header">
        <strong>Installed models</strong>
        <button type="button" className="model-refresh" onClick={() => setRevision((value) => value + 1)} disabled={loading}>
          <RefreshCw size={13} aria-hidden="true" /> Refresh
        </button>
      </div>
      {loading ? <small role="status">Checking local Ollama…</small> : result.error ? (
        <small role="status">
          {/[.!?]$/.test(result.error.trim()) ? result.error.trim() : `${result.error.trim()}.`} You can still enter a tag manually.
        </small>
      ) : result.tags.length === 0 ? <small role="status">No models installed. Use Ollama to install a model.</small> : (
        <select name="installed-model" aria-label="Installed models" value="" disabled={disabled}
          onChange={(event) => onChoose(event.target.value)}>
          <option value="" disabled>Choose an installed model</option>
          {result.tags.map((tag) => <option key={tag} value={tag}>{tag}</option>)}
        </select>
      )}
    </div>
  )
}
