import { useRef } from 'react'
import { ArrowUpRight, Link2, Settings2, Trash2 } from 'lucide-react'
import { agentIcon, type AgentIcons } from './AgentCard'
import type { WorkspaceHook } from './workspace'

export function Inspector({ useWorkspace, openAgent, icons }: {
  useWorkspace: WorkspaceHook
  openAgent?: (nodeId: string) => void
  icons?: AgentIcons
}) {
  const inspectorRef = useRef<HTMLElement>(null)
  const node = useWorkspace((state) => state.nodes.find(({ selected }) => selected))
  const edge = useWorkspace((state) => state.edges.find(({ selected }) => selected))
  const source = useWorkspace((state) => state.nodes.find(({ id }) => id === edge?.source)?.data.name)
  const target = useWorkspace((state) => state.nodes.find(({ id }) => id === edge?.target)?.data.name)
  const { editAgent, editEdge, removeAgent, removeEdge } = useWorkspace.getState()
  const Icon = node ? agentIcon(node.data.kind, icons) : Link2

  function handleRemoveAgent(id: string) {
    removeAgent(id)
    inspectorRef.current?.focus()
  }

  function handleRemoveEdge(id: string) {
    removeEdge(id)
    inspectorRef.current?.focus()
  }

  return (
    <aside ref={inspectorRef} className="inspector" aria-label="Inspector" tabIndex={-1}>
      <h2><Settings2 size={16} aria-hidden="true" /> Inspector</h2>
      {node ? (
        <div className="details" key={node.id}>
          <div className="detail-heading"><span className={`agent-icon ${node.data.kind}`}><Icon size={20} aria-hidden="true" /></span><div><strong>{node.data.name || 'Untitled agent'}</strong><small>Agent configuration</small></div></div>
          {openAgent && <button className="open-setup" onClick={() => openAgent(node.id)}>
            Open agent setup <ArrowUpRight size={15} aria-hidden="true" />
          </button>}
          <label>Name<input name="agent-name" maxLength={150} autoComplete="off" value={node.data.name} onChange={(e) => editAgent(node.id, { name: e.target.value })} /></label>
          <label>Role<input name="agent-role" maxLength={150} autoComplete="off" value={node.data.role} onChange={(e) => editAgent(node.id, { role: e.target.value })} /></label>
          <label>Description<textarea name="agent-description" maxLength={2000} rows={3} value={node.data.description} onChange={(e) => editAgent(node.id, { description: e.target.value })} /></label>
          <label>Agent endpoint<input name="agent-endpoint" type="url" spellCheck={false} autoComplete="off" placeholder="https://agent.example…" value={node.data.endpoint} onChange={(e) => editAgent(node.id, { endpoint: e.target.value })} /></label>
          <div className="metadata"><span>Protocol</span><strong>A2A</strong></div>

          {node.data.capabilities.length > 0 && <div className="capabilities"><span>Capabilities</span><div>{node.data.capabilities.map((item) => <span key={item}>{item}</span>)}</div></div>}
          <button className="delete" onClick={() => handleRemoveAgent(node.id)}><Trash2 size={15} aria-hidden="true" /> Remove agent</button>
        </div>
      ) : edge ? (
        <div className="details" key={edge.id}>
          <div className="detail-heading"><span className="agent-icon custom"><Icon size={20} aria-hidden="true" /></span><div><strong>Connection</strong><small>Directed link</small></div></div>
          <label>Label<input name="link-label" autoComplete="off" value={typeof edge.label === 'string' ? edge.label : ''} onChange={(e) => editEdge(edge.id, e.target.value)} /></label>
          <div className="metadata"><span>Source</span><strong>{source?.trim() || 'Untitled agent'}</strong></div>
          <div className="metadata"><span>Target</span><strong>{target?.trim() || 'Untitled agent'}</strong></div>
          <button className="delete" onClick={() => handleRemoveEdge(edge.id)}><Trash2 size={15} aria-hidden="true" /> Remove connection</button>
        </div>
      ) : <p className="empty">Select an agent or connection to edit its settings.</p>}
    </aside>
  )
}
