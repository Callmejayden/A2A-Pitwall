import { addEdge, applyEdgeChanges, applyNodeChanges, reconnectEdge, type Connection, type OnEdgesChange, type OnNodesChange, type OnReconnect } from '@xyflow/react'
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'
import { connectionStyle, type Agent, type AgentNode, type Workspace } from './graph'

type WorkspaceStore = Workspace & {
  onNodesChange: OnNodesChange<AgentNode>
  onEdgesChange: OnEdgesChange
  connect: (connection: Connection) => void
  reconnect: OnReconnect
  addAgent: (agent: Agent, position: AgentNode['position']) => void
  editAgent: (id: string, patch: Partial<Agent>) => void
  editEdge: (id: string, label: string) => void
  removeAgent: (id: string) => void
  removeEdge: (id: string) => void
}

export const createWorkspace = (name: string, initial: Workspace = { nodes: [], edges: [] }) => create<WorkspaceStore>()(persist((set) => ({
  ...initial,
  onNodesChange: (changes) => set(({ nodes, edges }) => {
    const updated = applyNodeChanges(changes, nodes)
    const ids = new Set(updated.map(({ id }) => id))
    return {
      nodes: updated,
      edges: changes.some(({ type }) => type === 'remove')
        ? edges.filter(({ source, target }) => ids.has(source) && ids.has(target))
        : edges,
    }
  }),
  onEdgesChange: (changes) => set(({ edges }) => ({ edges: applyEdgeChanges(changes, edges) })),
  connect: (connection) => set(({ edges }) => ({
    edges: addEdge({ ...connection, ...connectionStyle }, edges),
  })),
  reconnect: (edge, connection) => set(({ edges }) => ({
    edges: edges.some(({ id, source, target }) =>
      id !== edge.id && source === connection.source && target === connection.target
    ) ? edges : reconnectEdge(edge, connection, edges, { shouldReplaceId: false }),
  })),
  addAgent: (agent, position) => set(({ nodes, edges }) => ({
    nodes: [...nodes.map((node) => node.selected ? { ...node, selected: false } : node), {
      id: crypto.randomUUID(), type: 'agent', position, data: { ...agent }, selected: true,
    }],
    edges: edges.map((edge) => edge.selected ? { ...edge, selected: false } : edge),
  })),
  editAgent: (id, patch) => set(({ nodes }) => ({
    nodes: nodes.map((node) => node.id === id ? { ...node, data: { ...node.data, ...patch } } : node),
  })),
  editEdge: (id, label) => set(({ edges }) => ({
    edges: edges.map((edge) => edge.id === id ? { ...edge, label } : edge),
  })),
  removeAgent: (id) => set(({ nodes, edges }) => ({
    nodes: nodes.filter((node) => node.id !== id),
    edges: edges.filter(({ source, target }) => source !== id && target !== id),
  })),
  removeEdge: (id) => set(({ edges }) => ({ edges: edges.filter((edge) => edge.id !== id) })),
}), {
  name,
  storage: createJSONStorage(() => localStorage),
  partialize: ({ nodes, edges }): Workspace => ({
    nodes: nodes.map(({ id, type, position, data }) => ({ id, type, position, data })),
    edges: edges.map(({ id, source, target, sourceHandle, targetHandle, label }) => ({
      id, source, target, sourceHandle, targetHandle, label, ...connectionStyle,
    })),
  }),
}))

export type WorkspaceHook = ReturnType<typeof createWorkspace>
