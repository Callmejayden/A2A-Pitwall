import { useEffect, useState, type FormEvent } from 'react'
import { Check, Cpu, Send } from 'lucide-react'
import { ModelCatalog } from './ModelCatalog'
import { jsonRequest, request } from './api'
import { RequestTrace, type PromptRequestState } from './RequestTrace'

export type HarnessGraph = {
  nodes: { id: string; name: string; role: string; description: string }[]
  edges: { source: string; target: string }[]
}

type Instance = { node_id: string; model: string; outgoing: string[]; instructions_digest: string }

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
  const [verifiedInstructions, setVerifiedInstructions] = useState<{ text: string; digest: string } | null>(null)
  const checkingInstructions = instructions !== undefined && verifiedInstructions?.text !== instructions
  const draftChanged = instance && (
    model.trim() !== instance.model
    || (instructions !== undefined && !checkingInstructions && verifiedInstructions?.digest !== instance.instructions_digest)
  )

  useEffect(() => {
    if (instructions === undefined) return
    let current = true
    void crypto.subtle.digest('SHA-256', new TextEncoder().encode(instructions)).then((digest) => {
      const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
      if (current) setVerifiedInstructions({ text: instructions, digest: hex })
    })
    return () => { current = false }
  }, [instructions])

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
    if (!instance || checkingInstructions || draftChanged) return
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
      <div className="harness-heading">
        <span className="harness-icon"><Cpu size={19} aria-hidden="true" /></span>
        <div><h3>Ollama harness</h3><small>{instance ? 'Configured instance' : 'Local model configuration'}</small></div>
      </div>
      <ModelCatalog onChoose={setModel} disabled={busy} />
      <form className="harness-config" onSubmit={configure}>
        <label>Model tag<input name="model" autoComplete="off" spellCheck={false}
          value={model} onChange={(event) => setModel(event.target.value)}
          placeholder="e.g. qwen3:8b…" maxLength={200} required disabled={busy} /></label>
        {instructions !== undefined && <small>Apply the model and agent.md together.</small>}
        <button className="primary" disabled={busy || !model.trim()}>
          <Check size={15} aria-hidden="true" /> {instance ? 'Update harness' : 'Create harness'}
        </button>
      </form>
      {instance && <section className="harness-test" aria-label="Test prompt">
        <h3>Test prompt</h3>
        <p className="harness-status">Instance ready · {instance.model}</p>
        {draftChanged && <p className="harness-draft" role="status">Draft changed. Update the harness before testing.</p>}
        {instance.outgoing.length > 0 && <p className="harness-links">Configured links: {instance.outgoing.join(', ')}</p>}
        <form onSubmit={send}>
          <label>Prompt<textarea name="prompt" value={prompt} onChange={(event) => setPrompt(event.target.value)}
            rows={3} maxLength={8000} required disabled={busy || checkingInstructions || Boolean(draftChanged)} /></label>
          <button className="secondary" disabled={busy || checkingInstructions || draftChanged || !prompt.trim()}>
            <Send size={14} aria-hidden="true" /> Send prompt
          </button>
        </form>
        {reply && <div className="harness-reply" role="status"><strong>Model reply</strong><p>{reply}</p></div>}
        <RequestTrace key={configurationVersion} endpoint={base} current={promptRequest} />
        <button className="delete" onClick={remove} disabled={busy}>Remove harness</button>
      </section>}
      {busy && <p className="harness-feedback" role="status">Working…</p>}
      {error && <p className="harness-error" role="alert">{error}</p>}
    </section>
  )
}
