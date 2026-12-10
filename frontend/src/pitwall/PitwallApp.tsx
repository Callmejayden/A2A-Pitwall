import { useStore } from 'zustand'
import { Suspense, useEffect, useMemo, useState } from 'react'
import type { NodeProps } from '@xyflow/react'
import { Activity, Cpu, Flag, Gauge, Play } from 'lucide-react'
import { useSetup } from '../agent-setup/configuration'
import { ErrorBoundary } from '../ui/ErrorBoundary'
import { lazyRetry } from '../ui/lazyRetry'
import { Topbar } from '../ui/Topbar'
import { useAgentNavigation } from '../ui/useAgentNavigation'
import { AgentCard, type AgentIcons } from '../workspace/AgentCard'
import { Editor } from '../workspace/Editor'
import { connectionStyle, type AgentNode } from '../workspace/graph'
import { createWorkspace } from '../workspace/workspace'
import { agentTemplates, pitwall } from './fixtures'
import { ActivityPanel } from './ActivityPanel'
import { simulation } from './simulation'

const WorkspaceAgentSetup = lazyRetry(() => import('../agent-setup/WorkspaceAgentSetup'))

const pitwallIcons: AgentIcons = {
  engineer: Cpu,
  telemetry: Activity,
  strategy: Gauge,
}

const workspaceKey = 'nodal-pitwall-v1'
const useWorkspace = createWorkspace(workspaceKey, {
  nodes: pitwall.nodes,
  edges: pitwall.edges.map((edge) => ({ ...edge, ...connectionStyle })),
}, {
  onRemoveNodes: (ids) => ids.forEach((id) => useSetup.getState().remove(`${workspaceKey}:${id}`)),
})

function PitwallAgentNode(props: NodeProps<AgentNode>) {
  const status = useStore(simulation, (state) => (Object.hasOwn(state.agents, props.id) ? state.agents[props.id] : undefined))
  return <AgentCard {...props} icons={pitwallIcons} status={status ?? 'idle'} />
}

const nodeTypes = { agent: PitwallAgentNode }

export function PitwallApp() {
  const nodes = useWorkspace((state) => state.nodes)
  const edges = useWorkspace((state) => state.edges)
  const links = useStore(simulation, (state) => state.links)
  const running = useStore(simulation, (state) => state.running)
  const { agentId, openAgent, closeAgent, clearAgent } = useAgentNavigation()
  const [activityOpen, setActivityOpen] = useState(true)
  const start = nodes.find((node) => node.selected) ?? nodes.find((node) => node.data.kind === 'engineer') ?? nodes[0]
  const startName = start ? start.data.name.trim() || 'Untitled agent' : ''
  const displayEdges = useMemo(() => edges.map((edge) => {
    const status = Object.hasOwn(links, edge.id) ? links[edge.id] : undefined
    return status
      ? { ...edge, animated: status === 'running', className: `link-${status}` }
      : edge
  }), [edges, links])

  const setupNode = nodes.find((node) => node.id === agentId)

  useEffect(() => () => simulation.getState().cancel(), [])

  useEffect(() => {
    if (agentId !== null && !setupNode) clearAgent()
  }, [agentId, setupNode, clearAgent])

  useEffect(() => {
    if (setupNode) simulation.getState().cancel()
  }, [setupNode])

  if (setupNode) {
    return (
      <ErrorBoundary
        key={setupNode.id}
        onReset={() => { WorkspaceAgentSetup.reset(); closeAgent() }}
        onUnmountWithError={WorkspaceAgentSetup.reset}
      >
        <Suspense fallback={<p role="status">Opening agent setup…</p>}>
          <WorkspaceAgentSetup workspaceKey={workspaceKey} useWorkspace={useWorkspace}
            node={setupNode} close={closeAgent} />
        </Suspense>
      </ErrorBoundary>
    )
  }

  return (
    <div className="app">
      <Topbar active="pitwall" />
      <main id="workspace-main" tabIndex={-1} className="workspace-main">
        <section className="workspace-header">
          <div className="workspace-heading"><span className="workspace-icon"><Flag size={24} aria-hidden="true" /></span><div><h1>Pitwall</h1><p>Race strategy · Simulated with sample telemetry</p></div></div>
          <div className="workspace-actions">
            <span className="demo-label">{start ? `Start at ${startName}` : 'Add an agent to start'}</span>
            <button className="primary" disabled={running || !start} title={start ? `Run from ${startName}` : 'Add an agent to run the demo'} onClick={() => {
              if (!start) return
              setActivityOpen(true)
              void simulation.getState().run({ nodes, edges }, start.id)
            }}><Play size={15} fill="currentColor" aria-hidden="true" /> {running ? 'Running…' : 'Run demo'}</button>
          </div>
        </section>
        <Editor useWorkspace={useWorkspace} templates={agentTemplates} icons={pitwallIcons} nodeTypes={nodeTypes}
          displayEdges={displayEdges} openAgent={openAgent}
          activity={<ActivityPanel open={activityOpen} toggle={() => setActivityOpen(!activityOpen)} />} />
      </main>
    </div>
  )
}
