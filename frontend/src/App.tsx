import { useStore } from 'zustand'
import { lazy, Suspense, useMemo, useState } from 'react'
import type { NodeProps } from '@xyflow/react'
import { Flag, Play } from 'lucide-react'
import { Topbar } from './ui/Topbar'
import { useAgentNavigation } from './ui/useAgentNavigation'
import { AgentCard } from './workspace/AgentCard'
import { Editor } from './workspace/Editor'
import { connectionStyle, type AgentNode } from './workspace/graph'
import { createWorkspace } from './workspace/workspace'
import { agentTemplates, pitwall } from './pitwall/fixtures'
import { ActivityPanel } from './pitwall/ActivityPanel'
import { simulation } from './pitwall/simulation'

const WorkspaceAgentSetup = lazy(() => import('./agent-setup/WorkspaceAgentSetup'))

const workspaceKey = 'nodal-pitwall-v1'
const useWorkspace = createWorkspace(workspaceKey, {
  nodes: pitwall.nodes,
  edges: pitwall.edges.map((edge) => ({ ...edge, ...connectionStyle })),
})

function PitwallAgentNode(props: NodeProps<AgentNode>) {
  const status = useStore(simulation, (state) => state.agents[props.id])
  return <AgentCard {...props} status={status} />
}

const nodeTypes = { agent: PitwallAgentNode }

export function App() {
  const nodes = useWorkspace((state) => state.nodes)
  const edges = useWorkspace((state) => state.edges)
  const links = useStore(simulation, (state) => state.links)
  const running = useStore(simulation, (state) => state.running)
  const { agentId, openAgent, closeAgent } = useAgentNavigation()
  const [activityOpen, setActivityOpen] = useState(true)
  const start = nodes.find((node) => node.selected) ?? nodes.find((node) => node.data.kind === 'engineer') ?? nodes[0]
  const displayEdges = useMemo(() => edges.map((edge) => links[edge.id]
    ? { ...edge, animated: links[edge.id] === 'running', className: `link-${links[edge.id]}` }
    : edge), [edges, links])

  const setupNode = nodes.find((node) => node.id === agentId)
  if (setupNode) {
    return (
      <Suspense fallback={<p role="status">Opening agent setup…</p>}>
        <WorkspaceAgentSetup workspaceKey={workspaceKey} useWorkspace={useWorkspace}
          node={setupNode} close={closeAgent} />
      </Suspense>
    )
  }

  return (
    <div className="app">
      <Topbar active="pitwall" />
      <section className="workspace-header">
        <div className="workspace-heading"><span className="workspace-icon"><Flag size={24} aria-hidden="true" /></span><div><h1>Pitwall</h1><p>Race strategy · Simulated with sample telemetry</p></div></div>
        <div className="workspace-actions">
          <span className="demo-label">{start ? `Start at ${start.data.name.trim() || 'Untitled agent'}` : 'Add an agent to start'}</span>
          <button className="primary" disabled={running || !start} title={start ? `Run from ${start.data.name}` : 'Add an agent to run the demo'} onClick={() => {
            if (!start) return
            setActivityOpen(true)
            void simulation.getState().run({ nodes, edges }, start.id)
          }}><Play size={15} fill="currentColor" aria-hidden="true" /> {running ? 'Running…' : 'Run demo'}</button>
        </div>
      </section>
      <Editor useWorkspace={useWorkspace} templates={agentTemplates} nodeTypes={nodeTypes}
        displayEdges={displayEdges} openAgent={openAgent}
        activity={<ActivityPanel open={activityOpen} toggle={() => setActivityOpen(!activityOpen)} />} />
    </div>
  )
}
