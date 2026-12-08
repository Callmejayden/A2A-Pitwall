import { useStore } from 'zustand'
import { useMemo, useState } from 'react'
import type { NodeProps } from '@xyflow/react'
import { Box, CircleDot, GitFork, Play } from 'lucide-react'
import { AgentCard } from './workspace/AgentCard'
import { Editor } from './workspace/Editor'
import { connectionStyle, type AgentNode } from './workspace/graph'
import { createWorkspace } from './workspace/workspace'
import { agentTemplates, pitwall } from './pitwall/fixtures'
import { ActivityPanel } from './pitwall/ActivityPanel'
import { simulation } from './pitwall/simulation'
import { HarnessPanel, type HarnessGraph } from './harness/HarnessPanel'

const useWorkspace = createWorkspace('nodal-pitwall-v1', {
  nodes: pitwall.nodes,
  edges: pitwall.edges.map((edge) => ({ ...edge, ...connectionStyle })),
})

function readHarnessGraph(): HarnessGraph {
  const { nodes, edges } = useWorkspace.getState()
  return {
    nodes: nodes.map(({ id, data: { name, role, description } }) => ({ id, name, role, description })),
    edges: edges.map(({ source, target }) => ({ source, target })),
  }
}

function AgentHarness({ nodeId }: { nodeId: string }) {
  const [opened, setOpened] = useState(false)
  return (
    <details className="inspector-disclosure" onToggle={(event) => {
      if (event.currentTarget.open) setOpened(true)
    }}>
      <summary>Ollama &amp; request tracing</summary>
      {opened && <HarnessPanel nodeId={nodeId} readGraph={readHarnessGraph} />}
    </details>
  )
}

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
  const [activityOpen, setActivityOpen] = useState(true)
  const start = nodes.find((node) => node.selected) ?? nodes.find((node) => node.data.kind === 'engineer') ?? nodes[0]
  const displayEdges = useMemo(() => edges.map((edge) => links[edge.id]
    ? { ...edge, animated: links[edge.id] === 'running', className: `link-${links[edge.id]}` }
    : edge), [edges, links])

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span><GitFork size={18} /></span>Nodal</div>
        <a className="workspace-nav" href="./editor.html">Graph editor</a>
        <a className="workspace-nav" href="./harness.html">Local harness</a>
        <span className="local"><CircleDot size={13} /> Local workspace</span>
      </header>
      <section className="workspace-header">
        <div className="workspace-heading"><span className="workspace-icon"><Box size={23} /></span><div><h1>Pitwall</h1><p>Sim racing pit crew</p></div></div>
        <div className="workspace-actions">
          <span className="demo-label">{start ? `Start at ${start.data.name.trim() || 'Untitled agent'}` : 'Add an agent to start'}</span>
          <button className="primary" disabled={running || !start} title={start ? `Run from ${start.data.name}` : 'Add an agent to run the demo'} onClick={() => {
            if (!start) return
            setActivityOpen(true)
            void simulation.getState().run({ nodes, edges }, start.id)
          }}><Play size={15} fill="currentColor" /> {running ? 'Running…' : 'Run demo'}</button>
        </div>
      </section>
      <Editor useWorkspace={useWorkspace} templates={agentTemplates} nodeTypes={nodeTypes}
        displayEdges={displayEdges} agentDetails={(nodeId) => <AgentHarness nodeId={nodeId} />}
        activity={<ActivityPanel open={activityOpen} toggle={() => setActivityOpen(!activityOpen)} />} />
    </div>
  )
}
