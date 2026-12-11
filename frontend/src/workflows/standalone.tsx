import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Background, ReactFlow, Position, MarkerType } from '@xyflow/react'
import { Topbar } from '../ui/Topbar'
import '@xyflow/react/dist/style.css'
import '../style.css'
import './workflows.css'

const demos = {
  sequential: { title: 'Sequential handoff', description: 'Follow a brief through intake, editing, and publication.', agents: ['intake', 'editor', 'publisher'] },
  coordinator: { title: 'Coordinator and specialist', description: 'Choose a driver question and watch the engineer route it to one specialist.', agents: ['race-engineer', 'fuel-analyst', 'pace-analyst'] },
  parallel: { title: 'Parallel analysis', description: 'Watch the race desk request two independent reports and wait for both replies.', agents: ['race-desk', 'fuel-analyst', 'pace-analyst'] },
}
type Demo = keyof typeof demos
type Event = { kind: string; ms: number; text: string; sender?: string; target?: string; requestId?: string }
const label = (id: string) => id.replaceAll('-', ' ')

function Workflows() {
  const [demo, choose] = useState<Demo>('sequential')
  const [topic, setTopic] = useState('fuel')
  const [events, record] = useState<Event[]>([])
  const [requestId, inspect] = useState('')
  const selected = events.filter(event => event.requestId === requestId)
  const sent = selected.find(event => event.kind === 'send')
  const reply = selected.find(event => event.kind === 'reply')
  const [error, fail] = useState('')
  const [running, busy] = useState(false)
  const { agents, description } = demos[demo]
  const terminal = events.find(e => e.kind === 'complete' || e.kind === 'failed')
  const sends = events.filter(e => e.kind === 'send').length
  const replies = events.filter(e => e.kind === 'reply').length
  const chain = demo === 'sequential'
  const nodes = agents.map((id, i) => ({
    id, data: { label: label(id) }, position: { x: chain ? i * 205 : i ? 245 : 0, y: chain ? 0 : [58, 0, 116][i] },
    sourcePosition: Position.Right, targetPosition: Position.Left,
    className: events.some(e => e.kind === 'receive' && e.target === id) ? 'visited' : '',
  }))
  const edges = agents.slice(1).map((target, i) => {
    const source = agents[chain ? i : 0]
    const last = events.filter(e => e.sender === source && e.target === target).at(-1)
    return { source, target, id: source + target, animated: running && last?.kind === 'send',
      markerEnd: { type: MarkerType.ArrowClosed }, style: { stroke: last ? 'var(--accent)' : 'var(--line-strong)' } }
  })

  async function run() {
    busy(true); fail(''); record([]); inspect('')
    try {
      const response = await fetch('/api/workflows/' + demo + '?topic=' + topic, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', signal: AbortSignal.timeout(16000),
      })
      if (!response.ok || !response.body || !response.headers.get('content-type')?.includes('application/x-ndjson'))
        throw new Error('Start the local workflow host on port 8011 and try again.')
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
      let pending = ''
      let finished = false
      while (true) {
        const chunk = await reader.read()
        if (chunk.done) break
        const lines = (pending + chunk.value).split('\n')
        pending = lines.pop() ?? ''
        for (const line of lines) {
          const event: Event = JSON.parse(line)
          record(previous => [...previous, event])
          if (event.kind === 'failed' || event.kind === 'complete') finished = true
        }
      }
      if (!finished) throw new Error('The connection ended before the workflow finished.')
    } catch (problem) { fail(problem instanceof Error ? problem.message : 'Request failed.') }
    finally { busy(false) }
  }

  return <div className="app"><Topbar active="workflows" /><main id="workspace-main" className="workflow-page">
    <h1>Workflow demos</h1><p>Local A2A exchanges with deterministic agents and sample data.</p>
    <div className="workflow-actions">{(Object.keys(demos) as Demo[]).map(id =>
      <button key={id} className="secondary" disabled={running} aria-pressed={id === demo} onClick={() => {
        choose(id); record([]); inspect(''); fail('')
      }}>{demos[id].title}</button>)}</div>
    <section><h2>{demos[demo].title}</h2><p>{description}</p>
      <div className="workflow-actions">{demo === 'coordinator' && <label>Question <select value={topic} disabled={running} onChange={e => { setTopic(e.target.value); record([]); inspect(''); fail('') }}>
        <option value="fuel">Fuel range</option><option value="pace">Lap pace</option></select></label>}
      <button className="primary" disabled={running} onClick={run}>{running ? 'Running…' : 'Run workflow'}</button></div>
      <div className="workflow-map"><ReactFlow key={demo} nodes={nodes} edges={edges} fitView nodesDraggable={false} nodesConnectable={false} colorMode="dark"><Background /></ReactFlow></div>
    </section>
    {terminal && <section className="workflow-result" role="status" data-state={terminal.kind}>
      <small>{terminal.kind === 'complete' ? 'Run complete' : 'Run failed'} · {terminal.ms} ms · {replies} of {sends} replies</small>
      <h2>{terminal.text}</h2>
    </section>}
    <h2>Exchange timeline</h2>
    {sent && <section className="exchange-inspector" aria-label="Selected exchange">
      <button className="secondary" onClick={() => inspect('')}>Show all events</button>
      <h3>{sent.sender} → {sent.target}</h3>
      <small>Request {sent.requestId}</small>
      <p>{reply ? `Round trip: ${reply.ms - sent.ms} ms` : 'Awaiting reply'}</p>
    </section>}{error && <p role="alert">{error}</p>}
    {!events.length && !error && <p>{running ? 'Waiting for the first exchange…' : 'Run the workflow to inspect messages and replies.'}</p>}
    <ol role="log">{(sent ? selected : events).map((e,i) => <li key={i}><time>+{e.ms} ms</time><b>{e.kind}</b><div>
      <strong>{e.sender && e.target ? (e.kind === 'reply' ? e.target + ' → ' + e.sender : e.sender + ' → ' + e.target) : e.target}</strong>
      <p>{e.text}</p>{e.requestId && !sent && <button className="inspect-exchange" onClick={() => inspect(e.requestId!)}>Inspect exchange</button>}</div></li>)}</ol>
  </main></div>
}
createRoot(document.getElementById('root')!).render(<Workflows />)
