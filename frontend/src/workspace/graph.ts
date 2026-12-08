import { MarkerType, type Edge, type Node } from '@xyflow/react'

export type AgentKind = 'engineer' | 'telemetry' | 'strategy' | 'custom'
export type Agent = {
  kind: AgentKind
  name: string
  role: string
  description: string
  endpoint: string
  capabilities: string[]
}
export type AgentNode = Node<Agent, 'agent'>
export type Workspace = { nodes: AgentNode[]; edges: Edge[] }

export const customAgent: Agent = {
  kind: 'custom', name: 'New Agent', role: 'Agent',
  description: '', endpoint: '', capabilities: [],
}

export const connectionStyle = {
  type: 'smoothstep',
  markerEnd: { type: MarkerType.ArrowClosed, color: '#82786e' },
}
