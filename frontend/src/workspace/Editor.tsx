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

const NODE_W = 215
const NODE_H = 112
const VIEWPORT_MARGIN = 16
const SPAWN_COL_STEP = 240
const SPAWN_ROW_STEP = 136
const CARD_CLEARANCE_X = 235
const CARD_CLEARANCE_Y = 132
const TIGHT_CLEARANCE_PAD = 4
const FALLBACK_STAGGER = 24
const FALLBACK_STAGGER_LIMIT = 144

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), max)
}

function overlapsGenerous(candidate: { x: number; y: number }, existing: readonly AgentNode[]) {
  return existing.some(
    (node) =>
      Math.abs(node.position.x - candidate.x) < CARD_CLEARANCE_X
      && Math.abs(node.position.y - candidate.y) < CARD_CLEARANCE_Y,
  )
}

function overlapsTight(candidate: { x: number; y: number }, existing: readonly AgentNode[]) {
  return existing.some((node) => {
    const clearanceX = (node.measured?.width ?? NODE_W) + TIGHT_CLEARANCE_PAD
    const clearanceY = (node.measured?.height ?? NODE_H) + TIGHT_CLEARANCE_PAD
    return (
      Math.abs(node.position.x - candidate.x) < clearanceX
      && Math.abs(node.position.y - candidate.y) < clearanceY
    )
  })
}

function findSpawnPosition(
  topLeft: { x: number; y: number },
  bottomRight: { x: number; y: number },
  existing: readonly AgentNode[],
) {
  const centerX = Math.round((topLeft.x + bottomRight.x - NODE_W) / 2)
  const centerY = Math.round((topLeft.y + bottomRight.y - NODE_H) / 2)
  const rawMinX = Math.ceil(topLeft.x + VIEWPORT_MARGIN)
  const rawMaxX = Math.floor(bottomRight.x - NODE_W - VIEWPORT_MARGIN)
  const rawMinY = Math.ceil(topLeft.y + VIEWPORT_MARGIN)
  const rawMaxY = Math.floor(bottomRight.y - NODE_H - VIEWPORT_MARGIN)
  const minX = rawMinX <= rawMaxX ? rawMinX : centerX
  const maxX = rawMinX <= rawMaxX ? rawMaxX : centerX
  const minY = rawMinY <= rawMaxY ? rawMinY : centerY
  const maxY = rawMinY <= rawMaxY ? rawMaxY : centerY
  const originX = clamp(centerX, minX, maxX)
  const originY = clamp(centerY, minY, maxY)

  const candidates: Array<{ x: number; y: number }> = []
  const seen = new Set<string>()
  const addCandidate = (x: number, y: number) => {
    const cx = Math.round(clamp(x, minX, maxX))
    const cy = Math.round(clamp(y, minY, maxY))
    const key = `${cx},${cy}`
    if (seen.has(key)) return
    seen.add(key)
    candidates.push({ x: cx, y: cy })
  }

  addCandidate(originX, originY)

  const maxCols = Math.ceil(Math.max(originX - minX, maxX - originX) / SPAWN_COL_STEP)
  const maxRows = Math.ceil(Math.max(originY - minY, maxY - originY) / SPAWN_ROW_STEP)
  const maxRing = Math.min(Math.max(maxCols, maxRows, 1), 20)

  for (let ring = 1; ring <= maxRing; ring += 1) {
    const offsets: Array<{ col: number; row: number; dist: number }> = []
    for (let row = -ring; row <= ring; row += 1) {
      for (let col = -ring; col <= ring; col += 1) {
        if (Math.max(Math.abs(col), Math.abs(row)) !== ring) continue
        const dx = col * SPAWN_COL_STEP
        const dy = row * SPAWN_ROW_STEP
        offsets.push({ col, row, dist: dx * dx + dy * dy })
      }
    }
    offsets.sort((a, b) => a.dist - b.dist || a.row - b.row || a.col - b.col)
    for (const { col, row } of offsets) {
      addCandidate(originX + col * SPAWN_COL_STEP, originY + row * SPAWN_ROW_STEP)
    }
  }

  const spanX = maxX - minX
  const spanY = maxY - minY
  if (spanX > 0 || spanY > 0) {
    const cols = spanX > 0 ? Math.min(12, Math.max(2, Math.ceil(spanX / 60))) : 0
    const rows = spanY > 0 ? Math.min(12, Math.max(2, Math.ceil(spanY / 44))) : 0
    const fineGrid: Array<{ x: number; y: number; dist: number }> = []
    for (let r = 0; r <= rows; r += 1) {
      const y = rows > 0 ? Math.round(minY + (spanY * r) / rows) : minY
      for (let c = 0; c <= cols; c += 1) {
        const x = cols > 0 ? Math.round(minX + (spanX * c) / cols) : minX
        const dx = x - originX
        const dy = y - originY
        fineGrid.push({ x, y, dist: dx * dx + dy * dy })
      }
    }
    fineGrid.sort((a, b) => a.dist - b.dist || a.y - b.y || a.x - b.x)
    for (const point of fineGrid) {
      addCandidate(point.x, point.y)
    }
  }

  for (const candidate of candidates) {
    if (!overlapsGenerous(candidate, existing)) return candidate
  }
  for (const candidate of candidates) {
    if (!overlapsTight(candidate, existing)) return candidate
  }

  const staggerRangeX = Math.min(spanX, FALLBACK_STAGGER_LIMIT)
  const staggerRangeY = Math.min(spanY, FALLBACK_STAGGER_LIMIT)
  const offsetX = staggerRangeX > 0 ? (existing.length * FALLBACK_STAGGER) % (staggerRangeX + 1) : 0
  const offsetY = staggerRangeY > 0 ? (existing.length * FALLBACK_STAGGER) % (staggerRangeY + 1) : 0
  return {
    x: Math.round(clamp(minX + offsetX, minX, maxX)),
    y: Math.round(clamp(minY + offsetY, minY, maxY)),
  }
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
  const { screenToFlowPosition } = useReactFlow<AgentNode>()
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
    const topLeft = screenToFlowPosition({ x: bounds.left, y: bounds.top })
    const bottomRight = screenToFlowPosition({ x: bounds.right, y: bounds.bottom })
    const position = findSpawnPosition(topLeft, bottomRight, useWorkspace.getState().nodes)
    addAgent(agent, position)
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
        <div className="canvas-label"><GitFork size={15} aria-hidden="true" /><span>Agent network</span><span className="canvas-count">{nodes.length} {nodes.length === 1 ? 'agent' : 'agents'} · {edges.length} {edges.length === 1 ? 'link' : 'links'}</span></div>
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
