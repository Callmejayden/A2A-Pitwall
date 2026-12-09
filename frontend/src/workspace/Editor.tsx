import { useMemo, useRef, type ReactNode } from 'react'
import { Background, Controls, MiniMap, ReactFlow, useReactFlow, type Connection, type Edge, type NodeProps, type NodeTypes } from '@xyflow/react'
import { Box, GitFork, Plus } from 'lucide-react'
import { AgentCard, agentIcon, type AgentIcons } from './AgentCard'
import { Inspector } from './Inspector'
import { customAgent, type Agent, type AgentNode } from './graph'
import type { WorkspaceHook } from './workspace'

const defaultNodeTypes: NodeTypes = { agent: AgentCard }
const defaultEdgeOptions = {
  labelStyle: { fill: '#d6dce5', fontSize: 11 },
  labelBgStyle: { fill: '#252323', fillOpacity: 1 },
  labelBgPadding: [7, 5] as [number, number],
  labelBgBorderRadius: 5,
}

function validConnection(connection: Edge | Connection) {
  return connection.source !== connection.target
}

export function Editor({
  useWorkspace, templates = [], icons, nodeTypes, displayEdges, openAgent, activity,
}: {
  useWorkspace: WorkspaceHook
  templates?: readonly Agent[]
  icons?: AgentIcons
  nodeTypes?: NodeTypes
  displayEdges?: Edge[]
  openAgent?: (nodeId: string) => void
  activity?: ReactNode
}) {
  const nodes = useWorkspace((state) => state.nodes)
  const edges = useWorkspace((state) => state.edges)
  const canvas = useRef<HTMLElement>(null)
  const { getViewport, screenToFlowPosition } = useReactFlow<AgentNode>()
  const { addAgent, onNodesChange, onEdgesChange, connect, reconnect } = useWorkspace.getState()

  const resolvedNodeTypes = useMemo<NodeTypes>(() => {
    if (nodeTypes) return nodeTypes
    if (!icons) return defaultNodeTypes
    return {
      agent: (props: NodeProps<AgentNode>) => <AgentCard {...props} icons={icons} />,
    }
  }, [nodeTypes, icons])

  function add(agent: Agent) {
    if (!canvas.current) return
    const bounds = canvas.current.getBoundingClientRect()
    const { zoom } = getViewport()
    const offset = (nodes.length % 5) * 24
    addAgent(agent, screenToFlowPosition({
      x: bounds.left + bounds.width / 2 - 108 * zoom + offset,
      y: bounds.top + bounds.height / 2 - 52 * zoom + offset,
    }))
  }

  return (
    <div className={activity ? 'network-layout' : 'network-layout editor-only'}>
      <aside className="library" aria-label="Agent library">
        <h2><Box size={16} aria-hidden="true" /> Agent library</h2>
        <div className="library-content">
          <button className="add-agent" onClick={() => add(customAgent)}><Plus size={16} aria-hidden="true" /> Add agent</button>
          {templates.length > 0 && <h3 className="library-label">Templates</h3>}
          {templates.map((agent, index) => {
            const { kind } = agent
            const Icon = agentIcon(kind, icons)
            return <button key={`${kind}-${agent.name}-${index}`} className="template" onClick={() => add(agent)} aria-label={`Add ${agent.name}`}>
              <span className={`agent-icon ${kind}`}><Icon size={15} aria-hidden="true" /></span>
              <span><strong>{agent.name}</strong><small>{agent.role}</small></span>
              <Plus size={14} className="template-plus" aria-hidden="true" />
            </button>
          })}
        </div>
      </aside>
      <section ref={canvas} className="canvas" aria-label="Agent canvas">
        <ReactFlow nodes={nodes} edges={displayEdges ?? edges} nodeTypes={resolvedNodeTypes}
          onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
          onConnect={connect} onReconnect={reconnect} isValidConnection={validConnection}
          onNodeDoubleClick={openAgent ? (_, node) => openAgent(node.id) : undefined}
          defaultEdgeOptions={defaultEdgeOptions} colorMode="dark" fitView
          fitViewOptions={{ padding: 0.2, maxZoom: 1.2 }} minZoom={0.2} maxZoom={2}
          deleteKeyCode={['Backspace', 'Delete']} attributionPosition="bottom-left">
          <Background gap={22} size={1.2} color="#38404c" />
          <Controls position="bottom-left" showInteractive={false} />
          <MiniMap position="bottom-right" pannable zoomable nodeColor="#678aba" maskColor="#101012a8" />
        </ReactFlow>
        <div className="canvas-label"><GitFork size={15} aria-hidden="true" /><span>Agent network</span><span className="canvas-count">{nodes.length} agents · {edges.length} links</span></div>
        {nodes.length === 0 && <div className="canvas-empty">
          <GitFork size={30} aria-hidden="true" />
          <p>Add an agent to start your network.</p>
          <button className="secondary" onClick={() => add(customAgent)}>Add first agent</button>
        </div>}
      </section>
      <Inspector useWorkspace={useWorkspace} openAgent={openAgent} icons={icons} />
      {activity}
    </div>
  )
}
