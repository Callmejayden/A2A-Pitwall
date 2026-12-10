import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Check, Cpu, Send } from 'lucide-react'
import { createId } from '../ui/storage'
import { ModelCatalog } from './ModelCatalog'
import { extractErrorDetail, jsonRequest, request } from './api'
import { RequestTrace, type PromptRequestState } from './RequestTrace'

export type HarnessGraph = {
  nodes: { id: string; name: string; role: string; description: string }[]
  edges: { source: string; target: string }[]
}

type Instance = {
  node_id: string
  model: string
  outgoing: string[]
  instructions_digest: string
  tools?: string[]
  skills?: string[]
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
  const modelDraftRef = useRef(modelDraft)
  modelDraftRef.current = modelDraft
  const setModel = (value: string) => (modelDraftRef.current?.onChange ?? setLocalModel)(value)
  const [prompt, setPrompt] = useState('')
  const [reply, setReply] = useState('')
  const [instance, setInstance] = useState<Instance | null>(null)
  const [busy, setBusy] = useState(true)
  const busyRef = useRef(true)
  const actionControllerRef = useRef<AbortController | null>(null)
  const [error, setError] = useState('')
  const [configurationVersion, setConfigurationVersion] = useState(0)
  const [promptRequest, setPromptRequest] = useState<PromptRequestState | null>(null)
  const [verifiedInstructions, setVerifiedInstructions] = useState<{ text: string; digest: string | null } | null>(null)
  const checkingInstructions = instructions !== undefined && verifiedInstructions?.text !== instructions
  const digestUnavailable = instructions !== undefined && !checkingInstructions && verifiedInstructions?.digest === null
  const draftChanged = Boolean(instance && (
    model.trim() !== instance.model
    || (
      instructions !== undefined
      && !checkingInstructions
      && verifiedInstructions?.digest !== null
      && verifiedInstructions?.digest !== instance.instructions_digest
    )
  ))

  useEffect(() => {
    if (instructions === undefined) {
      setVerifiedInstructions(null)
      return
    }
    if (typeof crypto === 'undefined' || typeof crypto.subtle?.digest !== 'function') {
      setVerifiedInstructions({ text: instructions, digest: null })
      return
    }
    let current = true
    void crypto.subtle.digest('SHA-256', new TextEncoder().encode(instructions))
      .then((digest) => {
        const hex = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
        if (current) setVerifiedInstructions({ text: instructions, digest: hex })
      })
      .catch(() => {
        if (current) setVerifiedInstructions({ text: instructions, digest: null })
      })
    return () => { current = false }
  }, [instructions])

  useEffect(() => {
    const controller = new AbortController()
    actionControllerRef.current?.abort()
    actionControllerRef.current = null
    setInstance(null)
    setError('')
    setReply('')
    setPromptRequest(null)
    busyRef.current = true
    setBusy(true)

    async function loadInstance() {
      try {
        const response = await fetch(base, { signal: controller.signal }).catch((failure: unknown) => {
          if (controller.signal.aborted) throw failure
          throw new Error('Start the local harness bridge to use Ollama.')
        })
        const isJson = Boolean(response.headers.get('content-type')?.includes('application/json'))
        if (response.status === 404 && isJson) {
          if (!controller.signal.aborted) setInstance(null)
          return
        }
        if (!isJson) {
          if (response.status === 404 || response.status === 502 || response.status === 503 || response.status === 504 || response.ok) {
            throw new Error('Start the local harness bridge to use Ollama.')
          }
          throw new Error(`HTTP ${response.status}`)
        }
        let data: unknown
        try {
          data = await response.json()
        } catch {
          throw new Error(response.ok ? 'The local harness bridge returned an invalid response.' : `HTTP ${response.status}`)
        }
        if (!response.ok) {
          throw new Error(extractErrorDetail(data) ?? `HTTP ${response.status}`)
        }
        if (!data || typeof data !== 'object') {
          throw new Error('The local harness bridge returned an unexpected response.')
        }
        const saved = data as Instance
        if (controller.signal.aborted) return
        setInstance(saved)
        setLocalModel(saved.model)
        if (modelDraftRef.current && !modelDraftRef.current.value.trim()) {
          modelDraftRef.current.onChange(saved.model)
        }
      } catch (failure) {
        if (!controller.signal.aborted) {
          setError(failure instanceof Error ? failure.message : 'Start the local harness bridge to use Ollama.')
        }
      } finally {
        if (!controller.signal.aborted) {
          busyRef.current = false
          setBusy(false)
        }
      }
    }
    void loadInstance()
    return () => {
      controller.abort()
      actionControllerRef.current?.abort()
      actionControllerRef.current = null
    }
  }, [base])

  async function perform(action: (signal: AbortSignal) => Promise<void>) {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setError('')
    const controller = new AbortController()
    actionControllerRef.current = controller
    try {
      await action(controller.signal)
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure instanceof Error ? failure.message : 'Harness request failed.')
      }
    } finally {
      if (actionControllerRef.current === controller) {
        actionControllerRef.current = null
      }
      if (!controller.signal.aborted) {
        busyRef.current = false
        setBusy(false)
      }
    }
  }

  function configure(event: FormEvent) {
    event.preventDefault()
    const graph = readGraph()
    void perform(async (signal) => {
      const configured = await request<Instance>(base, { ...jsonRequest('PUT', { model, graph, instructions }), signal })
      if (signal.aborted) return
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
    void perform(async (signal) => {
      setReply('')
      const id = createId()
      const start = performance.now()
      setPromptRequest({ id, status: 'sending' })
      try {
        const result = await request<{ reply: string }>(
          `${base}/prompt`,
          { ...jsonRequest('POST', { prompt, request_id: id }), signal },
        )
        if (signal.aborted) return
        setReply(result.reply)
        setPromptRequest({ id, status: 'succeeded', elapsedMs: Math.round(performance.now() - start) })
      } catch (failure) {
        if (!signal.aborted) {
          setPromptRequest({ id, status: 'failed', elapsedMs: Math.round(performance.now() - start) })
        }
        throw failure
      }
    })
  }

  function remove() {
    void perform(async (signal) => {
      await request<void>(base, { method: 'DELETE', signal })
      if (signal.aborted) return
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
        {digestUnavailable && <small>Instruction change check is unavailable in this browser context; update the harness after editing agent.md.</small>}
        {instance.outgoing.length > 0 && <p className="harness-links">Configured links: {instance.outgoing.join(', ')}</p>}
        {instance.tools && instance.tools.length > 0 && <p className="harness-links">Tools: {instance.tools.join(', ')}</p>}
        {instance.skills && instance.skills.length > 0 && <p className="harness-links">Skills: {instance.skills.join(', ')}</p>}
        <form onSubmit={send}>
          <label>Prompt<textarea name="prompt" value={prompt} onChange={(event) => setPrompt(event.target.value)}
            rows={3} maxLength={8000} required disabled={busy || checkingInstructions || draftChanged} /></label>
          <button className="secondary" disabled={busy || checkingInstructions || draftChanged || !prompt.trim()}>
            <Send size={14} aria-hidden="true" /> Send prompt
          </button>
        </form>
        {reply && (
          <div className="harness-reply">
            <strong role="status">Model reply received</strong>
            <p>{reply}</p>
          </div>
        )}
        <RequestTrace key={configurationVersion} endpoint={base} current={promptRequest} />
        <button className="delete" onClick={remove} disabled={busy}>Remove harness</button>
      </section>}
      {busy && <p className="harness-feedback" role="status">Working…</p>}
      {error && <p className="harness-error" role="alert">{error}</p>}
    </section>
  )
}
