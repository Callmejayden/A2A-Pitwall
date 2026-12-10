import { useEffect, useRef, useState } from 'react'
import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider,
  type Connection, type Edge, type Node, type NodeProps,
} from '@xyflow/react'
import { ArrowLeft, ArrowRight, Bot, Cpu, FileText, Plug, Plus, Settings2, Trash2, Wrench } from 'lucide-react'
import { HarnessPanel, type HarnessGraph } from '../harness/HarnessPanel'
import { createId } from '../ui/storage'
import { initialDraft, useSetup, type Position as NodePosition, type Resource } from './configuration'
import '../harness/harness.css'
import './agent-setup.css'

const icons = { agent: Bot, model: Cpu, instructions: FileText, mcp: Plug, tool: Wrench }
type SetupCard = Node<{ title: string; subtitle: string; kind: keyof typeof icons }, 'setup'>

function SetupNode({ data, selected }: NodeProps<SetupCard>) {
  const Icon = icons[data.kind]
  return (
    <article className={`setup-node setup-${data.kind}${selected ? ' selected' : ''}`}>
      {data.kind !== 'agent' && (
        <Handle type="target" position={Position.Left} isConnectable={data.kind === 'tool'} aria-label={`${data.title} input`} />
      )}
      <span className="setup-icon"><Icon size={19} aria-hidden="true" /></span>
      <div><strong>{data.title}</strong><small>{data.subtitle}</small></div>
      {(data.kind === 'agent' || data.kind === 'mcp') && (
        <Handle type="source" position={Position.Right} aria-label={`${data.title} output`} />
      )}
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
  const [modelPanelActivated, setModelPanelActivated] = useState(false)
  const [dragPositions, setDragPositions] = useState<Record<string, NodePosition>>({})
  const dragPositionsRef = useRef<Record<string, NodePosition>>({})
  const backButton = useRef<HTMLButtonElement>(null)
  const inspector = useRef<HTMLElement>(null)
  useEffect(() => {
    backButton.current?.focus({ preventScroll: true })
  }, [])
  useEffect(() => {
    dragPositionsRef.current = {}
    setDragPositions({})
    setSelected('agent')
    setModelPanelActivated(false)
  }, [draftKey])
  const draft = useSetup((state) => (Object.hasOwn(state.drafts, draftKey) ? state.drafts[draftKey] : initialDraft))
  const update = useSetup((state) => state.update)
  const { configuration, positions } = draft
  const { model, instructions, resources } = configuration
  const name = agent.name.trim() || 'Untitled agent'
  const servers = resources.filter((resource) => resource.kind === 'mcp')
  const activeResource = resources.find(({ id }) => id === selected)

  function selectNode(id: string) {
    setSelected(id)
    if (id === 'model') setModelPanelActivated(true)
  }

  function focusInspector() {
    inspector.current?.focus({ preventScroll: true })
  }

  function inspectResource(id: string) {
    selectNode(id)
    if (window.matchMedia('(max-width: 760px)').matches) {
      focusInspector()
      inspector.current?.scrollIntoView({ block: 'start' })
    }
  }

  function editConfiguration(patch: Partial<typeof configuration>) {
    update(draftKey, (current) => ({
      ...current, configuration: { ...current.configuration, ...patch },
    }))
  }

  function editResource(next: Resource) {
    update(draftKey, (current) => ({
      ...current,
      configuration: {
        ...current.configuration,
        resources: current.configuration.resources.map((resource) => resource.id === next.id ? next : resource),
      },
    }))
  }

  function add(kind: Resource['kind']) {
    const id = createId()
    const resource: Resource = kind === 'mcp'
      ? { id, kind, name: 'MCP server', endpoint: '' }
      : { id, kind, name: 'Tool', description: '', serverId: '' }
    update(draftKey, (current) => {
      const lastRow = Math.max(136, ...current.configuration.resources.filter((item) => item.kind === kind)
        .map((item) => (Object.hasOwn(current.positions, item.id) ? current.positions[item.id].y : 136)))
      const position = { x: kind === 'tool' ? 515 : 258, y: lastRow + 92 }
      return {
        configuration: { ...current.configuration, resources: [...current.configuration.resources, resource] },
        positions: { ...current.positions, [id]: position },
      }
    })
    inspectResource(id)
  }

  function remove(id: string) {
    if (Object.hasOwn(dragPositionsRef.current, id)) {
      const nextDrag = { ...dragPositionsRef.current }
      delete nextDrag[id]
      dragPositionsRef.current = nextDrag
      setDragPositions(nextDrag)
    }
    update(draftKey, (current) => {
      const nextPositions = { ...current.positions }
      delete nextPositions[id]
      return {
        positions: nextPositions,
        configuration: {
          ...current.configuration,
          resources: current.configuration.resources.filter((resource) => resource.id !== id).map((resource) =>
            resource.kind === 'tool' && resource.serverId === id ? { ...resource, serverId: '' } : resource),
        },
      }
    })
    selectNode('agent')
    focusInspector()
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
    id,
    type: 'setup',
    data,
    position: Object.hasOwn(dragPositions, id)
      ? dragPositions[id]
      : Object.hasOwn(positions, id)
        ? positions[id]
        : { x: 0, y: 0 },
    selected: selected === id,
    ariaLabel: data.title,
  }))
  const edges: Edge[] = cards.slice(1).map(({ id }) => {
    const resource = resources.find((item) => item.id === id)
    const source = resource?.kind === 'tool' && resource.serverId && servers.some((server) => server.id === resource.serverId)
      ? resource.serverId
      : 'agent'
    return { id: `link-${id}`, source, target: id, className: resource ? 'setup-planned' : undefined }
  })

  return (
    <div className="app">
      <header className="topbar">
        <a className="skip-link" href="#workspace-main">Skip to setup graph</a>
        <button ref={backButton} className="setup-back" onClick={close}><ArrowLeft size={16} aria-hidden="true" /> Back to network</button>
      </header>
      <section className="workspace-header">
        <div className="workspace-heading">
          <span className="workspace-icon"><Bot size={23} aria-hidden="true" /></span>
          <div><h1>{name}</h1><p>Agent setup · {agent.role || 'Agent'}</p></div>
        </div>
      </section>
      <main id="workspace-main" tabIndex={-1} className="setup-layout">
        <aside className="library setup-library" aria-label="Setup resources">
          <h2><Settings2 size={16} aria-hidden="true" /> Setup resources</h2>
          <div className="library-content">
            <div className="setup-resources" role="group" aria-label="Inspect a setup node">
              {cards.map(({ id, data }) => {
                const Icon = icons[data.kind]
                return (
                  <button key={id} className={`setup-resource setup-${data.kind}`}
                    aria-pressed={id === selected} onClick={() => inspectResource(id)}>
                    <span className="setup-icon"><Icon size={15} aria-hidden="true" /></span>
                    <span>{id === 'agent' ? 'Agent identity' : data.title}</span>
                  </button>
                )
              })}
            </div>
            <div className="setup-add">
              <button className="add-agent" onClick={() => add('mcp')} aria-label="Add MCP server"><Plus size={15} aria-hidden="true" /> MCP server</button>
              <button className="add-agent" onClick={() => add('tool')} aria-label="Add tool"><Plus size={15} aria-hidden="true" /> Tool</button>
            </div>
          </div>
        </aside>
        <section className="canvas" aria-label="Agent setup canvas">
          <ReactFlowProvider>
            <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} defaultEdgeOptions={edgeDefaults}
              nodesFocusable colorMode="dark" fitView fitViewOptions={{ padding: 0.22, maxZoom: 1.2 }}
              minZoom={0.2} maxZoom={2} deleteKeyCode={null} multiSelectionKeyCode={null}
              onPaneClick={() => selectNode('agent')}
              onNodesChange={(changes) => {
                const nextDrag = { ...dragPositionsRef.current }
                let dragChanged = false
                const committed: [string, NodePosition][] = []
                for (const change of changes) {
                  if (change.type === 'select' && change.selected) selectNode(change.id)
                  if (change.type !== 'position') continue
                  if (change.dragging) {
                    if (change.position) {
                      nextDrag[change.id] = change.position
                      dragChanged = true
                    }
                  } else {
                    const finalPosition = change.position ?? (Object.hasOwn(nextDrag, change.id) ? nextDrag[change.id] : undefined)
                    if (finalPosition) committed.push([change.id, finalPosition])
                    if (Object.hasOwn(nextDrag, change.id)) {
                      delete nextDrag[change.id]
                      dragChanged = true
                    }
                  }
                }
                if (dragChanged) {
                  dragPositionsRef.current = nextDrag
                  setDragPositions(nextDrag)
                }
                if (committed.length) {
                  update(draftKey, (current) => ({
                    ...current, positions: { ...current.positions, ...Object.fromEntries(committed) },
                  }))
                }
              }}
              isValidConnection={canConnect}
              onConnect={(connection) => {
                if (!canConnect(connection)) return
                const serverId = connection.source === 'agent' ? '' : connection.source
                update(draftKey, (current) => ({
                  ...current,
                  configuration: {
                    ...current.configuration,
                    resources: current.configuration.resources.map((resource) =>
                      resource.id === connection.target && resource.kind === 'tool'
                        ? { ...resource, serverId }
                        : resource),
                  },
                }))
              }}>
              <Background gap={22} size={1.2} color="#38404c" />
              <Controls position="bottom-left" showInteractive={false} />
            </ReactFlow>
          </ReactFlowProvider>
          <div className="canvas-label"><Settings2 size={15} aria-hidden="true" /> Setup graph</div>
          {resources.length > 0 && <div className="setup-legend"><i aria-hidden="true" /> Planned connection</div>}
        </section>
        <aside ref={inspector} tabIndex={-1} className="inspector" aria-label="Setup inspector">
          <h2><Settings2 size={16} aria-hidden="true" /> Inspector</h2>
          <div className="details">
            {selected === 'agent' && <>
              <h3>Agent identity</h3>
              <div className="metadata"><span>Role</span><strong>{agent.role || 'Agent'}</strong></div>
              {agent.description && <p>{agent.description}</p>}
              <button className="open-setup" onClick={() => { selectNode('model'); focusInspector() }}>Configure model <ArrowRight size={15} aria-hidden="true" /></button>
              <button className="secondary" onClick={() => { selectNode('instructions'); focusInspector() }}>Edit agent.md</button>
            </>}
            {(modelPanelActivated || selected === 'model') && (
              <div className="setup-model-panel" hidden={selected !== 'model'}>
                <HarnessPanel
                  nodeId={agent.id}
                  readGraph={readGraph}
                  instructions={instructions}
                  modelDraft={{ value: model, onChange: (value) => editConfiguration({ model: value }) }}
                />
              </div>
            )}
            {selected === 'instructions' && <>
              <h3>Instructions draft</h3>
              <label>agent.md<textarea name="instructions" className="mono" rows={12} maxLength={8000} value={instructions}
                onChange={(event) => editConfiguration({ instructions: event.target.value })} /></label>
              <small>Saved in this browser. Create or update the harness to use these instructions in Ollama.</small>
            </>}
            {activeResource && <>
              <h3>{activeResource.kind === 'mcp' ? 'MCP server plan' : 'Tool plan'}</h3>
              <label>Name<input name="resource-name" autoComplete="off" value={activeResource.name} maxLength={100}
                onChange={(event) => editResource({ ...activeResource, name: event.target.value })} /></label>
              {activeResource.kind === 'mcp' ? (
                <label>Endpoint URL<input name="mcp-endpoint" type="url" spellCheck={false} autoComplete="off" value={activeResource.endpoint} maxLength={500} placeholder="https://example.com/mcp…"
                  onChange={(event) => editResource({ ...activeResource, endpoint: event.target.value })} /></label>
              ) : <>
                <label>Source<select name="tool-source" value={servers.some((server) => server.id === activeResource.serverId) ? activeResource.serverId : ''}
                  onChange={(event) => editResource({ ...activeResource, serverId: event.target.value })}>
                  <option value="">Direct tool</option>
                  {servers.map((server) => <option key={server.id} value={server.id}>{server.name || 'MCP server'}</option>)}
                </select></label>
                <label>Description<textarea name="tool-description" rows={4} value={activeResource.description} maxLength={1000}
                  onChange={(event) => editResource({ ...activeResource, description: event.target.value })} /></label>
              </>}
              <small>Planned resources are saved locally. MCP discovery and tool execution are inactive.</small>
              <button className="delete" onClick={() => remove(activeResource.id)}><Trash2 size={15} aria-hidden="true" /> Remove {activeResource.kind === 'tool' ? 'tool' : 'server'}</button>
            </>}
          </div>
        </aside>
      </main>
    </div>
  )
}
