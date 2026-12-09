import { useState } from 'react'
import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider,
  type Connection, type Edge, type Node, type NodeProps,
} from '@xyflow/react'
import { ArrowLeft, Bot, Cpu, FileText, Plug, Plus, Settings2, Trash2, Wrench } from 'lucide-react'
import { HarnessPanel, type HarnessGraph } from '../harness/HarnessPanel'
import { initialDraft, useSetup, type Resource } from './configuration'
import '../harness/harness.css'
import './agent-setup.css'

const icons = { agent: Bot, model: Cpu, instructions: FileText, mcp: Plug, tool: Wrench }
type SetupCard = Node<{ title: string; subtitle: string; kind: keyof typeof icons }, 'setup'>

function SetupNode({ data, selected }: NodeProps<SetupCard>) {
  const Icon = icons[data.kind]
  return (
    <article className={`setup-node setup-${data.kind}${selected ? ' selected' : ''}`}>
      {data.kind !== 'agent' && <Handle type="target" position={Position.Left} isConnectable={data.kind === 'tool'} />}
      <span className="setup-icon"><Icon size={19} /></span>
      <div><strong>{data.title}</strong><small>{data.subtitle}</small></div>
      {(data.kind === 'agent' || data.kind === 'mcp') && <Handle type="source" position={Position.Right} />}
    </article>
  )
}

const nodeTypes = { setup: SetupNode }
const edgeDefaults = { type: 'smoothstep', selectable: false, markerEnd: { type: MarkerType.ArrowClosed, color: '#82786e' } }

export function AgentSetup({ agent, draftKey, readGraph, close }: {
  agent: { id: string; name: string; role: string; description: string }
  draftKey: string
  readGraph: () => HarnessGraph
  close: () => void
}) {
  const [selected, setSelected] = useState('agent')
  const draft = useSetup((state) => state.drafts[draftKey] ?? initialDraft)
  const update = useSetup((state) => state.update)
  const { configuration, positions } = draft
  const { model, instructions, resources } = configuration
  const name = agent.name.trim() || 'Untitled agent'
  const servers = resources.filter((resource) => resource.kind === 'mcp')
  const activeResource = resources.find(({ id }) => id === selected)

  function editConfiguration(patch: Partial<typeof configuration>) {
    update(draftKey, (current) => ({
      ...current, configuration: { ...current.configuration, ...patch },
    }))
  }

  function editResource(next: Resource) {
    editConfiguration({ resources: resources.map((resource) => resource.id === next.id ? next : resource) })
  }

  function add(kind: Resource['kind']) {
    const id = crypto.randomUUID()
    const resource: Resource = kind === 'mcp'
      ? { id, kind, name: 'MCP server', endpoint: '' }
      : { id, kind, name: 'Tool', description: '', serverId: '' }
    const lastRow = Math.max(136, ...resources.filter((item) => item.kind === kind)
      .map((item) => positions[item.id]?.y ?? 136))
    const position = { x: kind === 'tool' ? 515 : 258, y: lastRow + 92 }
    update(draftKey, (current) => ({
      configuration: { ...current.configuration, resources: [...current.configuration.resources, resource] },
      positions: { ...current.positions, [id]: position },
    }))
    setSelected(id)
  }

  function remove(id: string) {
    update(draftKey, (current) => {
      const positions = { ...current.positions }
      delete positions[id]
      return {
        positions,
        configuration: {
          ...current.configuration,
          resources: current.configuration.resources.filter((resource) => resource.id !== id).map((resource) =>
            resource.kind === 'tool' && resource.serverId === id ? { ...resource, serverId: '' } : resource),
        },
      }
    })
    setSelected('agent')
  }

  function canConnect({ source, target }: Connection | Edge) {
    return resources.some((resource) => resource.id === target && resource.kind === 'tool')
      && (source === 'agent' || servers.some((server) => server.id === source))
  }

  const cards: { id: string; data: SetupCard['data'] }[] = [
    { id: 'agent', data: { title: name, subtitle: agent.role || 'Agent', kind: 'agent' } },
    { id: 'model', data: { title: 'Ollama model', subtitle: model.trim() || 'Choose a model tag', kind: 'model' } },
    { id: 'instructions', data: { title: 'agent.md', subtitle: instructions.trim() ? 'Instructions drafted' : 'Instructions draft', kind: 'instructions' } },
    ...resources.map(({ id, kind, name }) => ({ id, data: { kind, title: name.trim() || (kind === 'mcp' ? 'MCP server' : 'Tool'), subtitle: 'Planned' } })),
  ]
  const nodes: SetupCard[] = cards.map(({ id, data }) => ({
    id, type: 'setup', data, position: positions[id] ?? { x: 0, y: 0 }, selected: selected === id,
    ariaLabel: data.title,
  }))
  const edges: Edge[] = cards.slice(1).map(({ id }) => {
    const resource = resources.find((item) => item.id === id)
    const source = resource?.kind === 'tool' && resource.serverId ? resource.serverId : 'agent'
    return { id: `link-${id}`, source, target: id, className: resource ? 'setup-planned' : undefined }
  })

  return (
    <div className="app">
      <header className="topbar">
        <button className="setup-back" onClick={close}><ArrowLeft size={16} /> Back to network</button>
      </header>
      <section className="workspace-header">
        <div className="workspace-heading">
          <span className="workspace-icon"><Bot size={23} /></span>
          <div><h1>{name}</h1><p>Agent setup · {agent.role || 'Agent'}</p></div>
        </div>
      </section>
      <main className="setup-layout">
        <aside className="library setup-library" aria-label="Setup resources">
          <h2><Plug size={16} /> Resources</h2>
          <div className="library-content">
            <button className="add-agent" onClick={() => add('mcp')}><Plus size={15} /> MCP server</button>
            <button className="add-agent" onClick={() => add('tool')}><Plus size={15} /> Tool</button>
            <p>MCP servers and tools are saved as plans. Drag a connection to assign a tool to a server.</p>
          </div>
        </aside>
        <section className="canvas" aria-label="Agent setup canvas">
          <ReactFlowProvider>
            <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} defaultEdgeOptions={edgeDefaults}
              nodesFocusable colorMode="dark" fitView fitViewOptions={{ padding: 0.22, maxZoom: 1.2 }}
              minZoom={0.2} maxZoom={2} deleteKeyCode={null} multiSelectionKeyCode={null}
              onPaneClick={() => setSelected('agent')}
              onNodesChange={(changes) => {
                for (const change of changes) {
                  if (change.type === 'select' && change.selected) setSelected(change.id)
                }
                const moved = changes.flatMap((change) =>
                  change.type === 'position' && change.position ? [[change.id, change.position] as const] : [])
                if (moved.length) update(draftKey, (current) => ({
                  ...current, positions: { ...current.positions, ...Object.fromEntries(moved) },
                }))
              }}
              isValidConnection={canConnect}
              onConnect={(connection) => {
                const tool = resources.find((resource) => resource.id === connection.target)
                if (tool?.kind === 'tool' && canConnect(connection)) {
                  editResource({ ...tool, serverId: connection.source === 'agent' ? '' : connection.source })
                }
              }}>
              <Background gap={21} size={1.2} color="#3a3737" />
              <Controls position="bottom-left" showInteractive={false} />
            </ReactFlow>
          </ReactFlowProvider>
          <div className="canvas-label"><Settings2 size={15} /> Setup graph</div>
        </section>
        <aside className="inspector" aria-label="Setup inspector">
          <h2><Settings2 size={16} /> Inspector</h2>
          <div className="details">
            {selected === 'agent' && <>
              <strong>Agent identity</strong>
              <div className="metadata"><span>Role</span><strong>{agent.role || 'Agent'}</strong></div>
              {agent.description && <p>{agent.description}</p>}
              <button className="harness-action" onClick={() => setSelected('model')}>Configure model</button>
              <button className="harness-action" onClick={() => setSelected('instructions')}>Edit agent.md</button>
            </>}
            {selected === 'model' && <HarnessPanel nodeId={agent.id} readGraph={readGraph} instructions={instructions}
              modelDraft={{ value: model, onChange: (value) => editConfiguration({ model: value }) }} />}
            {selected === 'instructions' && <>
              <strong>Instructions draft</strong>
              <label>agent.md<textarea rows={12} maxLength={8000} value={instructions}
                onChange={(event) => editConfiguration({ instructions: event.target.value })} /></label>
              <small>Saved in this browser. Create or update the harness to use these instructions in Ollama.</small>
            </>}
            {activeResource && <>
              <strong>{activeResource.kind === 'mcp' ? 'MCP server plan' : 'Tool plan'}</strong>
              <label>Name<input value={activeResource.name} maxLength={100}
                onChange={(event) => editResource({ ...activeResource, name: event.target.value })} /></label>
              {activeResource.kind === 'mcp' ? (
                <label>Endpoint URL<input value={activeResource.endpoint} maxLength={500} placeholder="https://example.com/mcp"
                  onChange={(event) => editResource({ ...activeResource, endpoint: event.target.value })} /></label>
              ) : <>
                <label>Source<select value={activeResource.serverId}
                  onChange={(event) => editResource({ ...activeResource, serverId: event.target.value })}>
                  <option value="">Direct tool</option>
                  {servers.map((server) => <option key={server.id} value={server.id}>{server.name || 'MCP server'}</option>)}
                </select></label>
                <label>Description<textarea rows={4} value={activeResource.description} maxLength={1000}
                  onChange={(event) => editResource({ ...activeResource, description: event.target.value })} /></label>
              </>}
              <small>Planned only. These settings do not connect to servers or execute tools.</small>
              <button className="delete" onClick={() => remove(activeResource.id)}><Trash2 size={15} /> Remove {activeResource.kind === 'tool' ? 'tool' : 'server'}</button>
            </>}
          </div>
        </aside>
      </main>
    </div>
  )
}
