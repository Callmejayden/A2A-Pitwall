import { useEffect, useState, type FormEvent } from 'react'
import { Cpu } from 'lucide-react'
import { RequestTrace, type PromptRequestState } from './RequestTrace'

export type HarnessGraph = {
  nodes: { id: string; name: string; role: string; description: string }[]
  edges: { source: string; target: string }[]
}

type Instance = { node_id: string; model: string; outgoing: string[] }

async function request<T>(url: string, options?: RequestInit): Promise<T> {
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

function jsonRequest(method: 'PUT' | 'POST', body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export function HarnessPanel({ nodeId, readGraph, modelDraft, instructions }: {
  nodeId: string
  readGraph: () => HarnessGraph
  modelDraft?: { value: string; onChange: (model: string) => void }
  instructions?: string
}) {
  const base = `/api/harnesses/${encodeURIComponent(nodeId)}`
  const [localModel, setLocalModel] = useState('')
  const model = modelDraft?.value ?? localModel
  const setModel = modelDraft?.onChange ?? setLocalModel
  const [prompt, setPrompt] = useState('')
  const [reply, setReply] = useState('')
  const [instance, setInstance] = useState<Instance | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [configurationVersion, setConfigurationVersion] = useState(0)
  const [promptRequest, setPromptRequest] = useState<PromptRequestState | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    async function loadInstance() {
      try {
        const response = await fetch(base, { signal: controller.signal })
        if (response.status === 404 && response.headers.get('content-type')?.includes('application/json')) return
        if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) {
          throw new Error()
        }
        const saved: Instance = await response.json()
        setInstance(saved)
        setLocalModel(saved.model)
      } catch {
        if (!controller.signal.aborted) setError('Start the local harness bridge to use Ollama.')
      } finally {
        if (!controller.signal.aborted) setBusy(false)
      }
    }
    void loadInstance()
    return () => controller.abort()
  }, [base])

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Harness request failed.')
    } finally {
      setBusy(false)
    }
  }

  function configure(event: FormEvent) {
    event.preventDefault()
    const graph = readGraph()
    void perform(async () => {
      const configured = await request<Instance>(base, jsonRequest('PUT', { model, graph, instructions }))
      setInstance(configured)
      setConfigurationVersion((version) => version + 1)
      setModel(configured.model)
      setPromptRequest(null)
      setReply('')
    })
  }

  function send(event: FormEvent) {
    event.preventDefault()
    void perform(async () => {
      setReply('')
      const id = crypto.randomUUID()
      const start = performance.now()
      setPromptRequest({ id, status: 'sending' })
      try {
        const result = await request<{ reply: string }>(`${base}/prompt`, jsonRequest('POST', { prompt, request_id: id }))
        setReply(result.reply)
        setPromptRequest({ id, status: 'succeeded', elapsedMs: Math.round(performance.now() - start) })
      } catch (failure) {
        setPromptRequest({ id, status: 'failed', elapsedMs: Math.round(performance.now() - start) })
        throw failure
      }
    })
  }

  function remove() {
    void perform(async () => {
      await request<void>(base, { method: 'DELETE' })
      setInstance(null)
      setPromptRequest(null)
      setReply('')
    })
  }

  return (
    <section className="harness" aria-label="Ollama harness">
      <h3><Cpu size={15} /> Ollama harness</h3>
      <form onSubmit={configure}>
        <label>Model tag<input value={model} onChange={(event) => setModel(event.target.value)}
          placeholder="Installed Ollama model tag" maxLength={200} required disabled={busy} /></label>
        <button className="harness-action" disabled={busy || !model.trim()}>{instance ? 'Update harness' : 'Create harness'}</button>
        {instructions !== undefined && <small>Apply the current model and agent.md draft when you create or update.</small>}
      </form>
      {instance && <>
        <p className="harness-status">Instance ready · {instance.model}</p>
        <p className="harness-links">{instance.outgoing.length > 0
          ? `Configured links: ${instance.outgoing.join(', ')}`
          : 'No outgoing links configured'}</p>
        <form onSubmit={send}>
          <label>Prompt<textarea value={prompt} onChange={(event) => setPrompt(event.target.value)}
            rows={3} maxLength={8000} required disabled={busy} /></label>
          <button className="harness-action" disabled={busy || !prompt.trim()}>Send prompt</button>
        </form>
        <RequestTrace key={configurationVersion} endpoint={base} current={promptRequest} />
        {reply && <div className="harness-reply" role="status">{reply}</div>}
        <button className="delete" onClick={remove} disabled={busy}>Remove harness</button>
      </>}
      {busy && <p role="status">Working…</p>}
      {error && <p className="harness-error" role="alert">{error}</p>}
    </section>
  )
}
