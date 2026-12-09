import { useEffect, useState } from 'react'
import { ListTree } from 'lucide-react'

type Trace = {
  request_id: string
  status: 'running' | 'succeeded' | 'failed'
  http_status: number | null
  steps: { elapsed_ms: number; function: string; detail: string }[]
}

export type PromptRequestState = {
  id: string
  status: 'sending' | 'succeeded' | 'failed'
  elapsedMs?: number
}

const MAX_ORPHAN_POLLS = 60

export function RequestTrace({ endpoint, current }: { endpoint: string; current: PromptRequestState | null }) {
  const [checked, setChecked] = useState<{ endpoint: string; id: string } | null>(null)
  const [traceState, setTraceState] = useState<{ endpoint: string; trace: Trace | null } | null>(null)

  useEffect(() => {
    setTraceState(null)
    setChecked(null)
  }, [endpoint])

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    let orphanPolls = 0

    async function load() {
      let shouldPoll = current?.status === 'sending'
      try {
        const response = await fetch(`${endpoint}/trace`, { signal: controller.signal, cache: 'no-store' })
        if (response.ok && response.headers.get('content-type')?.includes('application/json')) {
          const latest: Trace | null = await response.json()
          if (!controller.signal.aborted) {
            setTraceState({ endpoint, trace: latest })
            if (!current && latest?.status === 'running' && orphanPolls < MAX_ORPHAN_POLLS) {
              orphanPolls += 1
              shouldPoll = true
            }
          }
        }
      } catch {
        // The prompt request reports its own network error.
      }
      if (!controller.signal.aborted) {
        if (!shouldPoll && current) setChecked({ endpoint, id: current.id })
        if (shouldPoll) timer = window.setTimeout(load, 400)
      }
    }
    void load()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [endpoint, current])

  const trace = traceState?.endpoint === endpoint ? traceState.trace : null
  const checkedId = checked?.endpoint === endpoint ? checked.id : null
  const matching = current && trace?.request_id !== current.id ? null : trace
  const id = current?.id ?? matching?.request_id
  const status = current?.status === 'failed'
    ? 'failed'
    : current?.status === 'succeeded' && matching?.status === 'running'
      ? 'succeeded'
      : matching?.status ?? current?.status
  if (!id) return null

  return (
    <section className="request-trace" aria-label="Ollama request trace">
      <h3><ListTree size={15} aria-hidden="true" /> Ollama request trace</h3>
      <div className="trace-status" role="status">
        <strong className={status === 'failed' ? 'harness-error' : undefined}>{status}</strong>
        {matching?.http_status != null && <span>HTTP {matching.http_status}</span>}
        {current?.elapsedMs !== undefined && <span>{current.elapsedMs} ms round trip</span>}
      </div>
      <code className="trace-id" title="Request ID">{id}</code>
      {!matching && <p>{status === 'sending' ? 'Waiting for the bridge…' : checkedId === id ? 'No bridge trace was recorded for this request.' : 'Loading the bridge trace…'}</p>}
      {matching && <ol>{matching.steps.map((step, index) => (
        <li key={index}>
          <span className="trace-time">+{step.elapsed_ms} ms</span>
          <div><code>{step.function}</code><p>{step.detail}</p></div>
        </li>
      ))}</ol>}
    </section>
  )
}
