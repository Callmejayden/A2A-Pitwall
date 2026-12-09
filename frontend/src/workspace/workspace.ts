import { addEdge, applyEdgeChanges, applyNodeChanges, reconnectEdge, type Connection, type Edge, type OnEdgesChange, type OnNodesChange, type OnReconnect } from '@xyflow/react'
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'
import { createId, safeLocalStorage } from '../ui/storage'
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

export type WorkspaceOptions = {
  onRemoveNodes?: (ids: string[]) => void
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function sanitizeNode(value: unknown): AgentNode | null {
  if (!isRecord(value)) return null
  if (typeof value.id !== 'string' || !value.id.trim()) return null
  if (!isRecord(value.position)) return null
  const { x, y } = value.position
  if (typeof x !== 'number' || !Number.isFinite(x) || typeof y !== 'number' || !Number.isFinite(y)) return null
  if (!isRecord(value.data)) return null
  const d = value.data
  const data: Agent = {
    kind: typeof d.kind === 'string' && d.kind.trim() ? d.kind : 'custom',
    name: typeof d.name === 'string' ? d.name : '',
    role: typeof d.role === 'string' ? d.role : '',
    description: typeof d.description === 'string' ? d.description : '',
    endpoint: typeof d.endpoint === 'string' ? d.endpoint : '',
    capabilities: Array.isArray(d.capabilities)
      ? d.capabilities.filter((item): item is string => typeof item === 'string')
      : [],
  }
  return { id: value.id, type: 'agent', position: { x, y }, data }
}

function sanitizeEdge(value: unknown, validNodeIds: Set<string>): Edge | null {
  if (!isRecord(value)) return null
  if (typeof value.id !== 'string' || !value.id.trim()) return null
  if (typeof value.source !== 'string' || typeof value.target !== 'string') return null
  if (value.source === value.target || !validNodeIds.has(value.source) || !validNodeIds.has(value.target)) return null
  const edge: Edge = {
    id: value.id,
    source: value.source,
    target: value.target,
    ...connectionStyle,
  }
  if (typeof value.sourceHandle === 'string' || value.sourceHandle === null) edge.sourceHandle = value.sourceHandle
  if (typeof value.targetHandle === 'string' || value.targetHandle === null) edge.targetHandle = value.targetHandle
  if (typeof value.label === 'string') edge.label = value.label
  return edge
}

function mergeWorkspaceState(persistedState: unknown, currentState: WorkspaceStore): WorkspaceStore {
  if (!isRecord(persistedState)) return currentState
  const { nodes: rawNodes, edges: rawEdges } = persistedState
  if (!Array.isArray(rawNodes) || !Array.isArray(rawEdges)) return currentState

  const nodes: AgentNode[] = []
  const seenNodeIds = new Set<string>()
  for (const item of rawNodes) {
    const node = sanitizeNode(item)
    if (node && !seenNodeIds.has(node.id)) {
      seenNodeIds.add(node.id)
      nodes.push(node)
    }
  }
  if (rawNodes.length > 0 && nodes.length === 0) return currentState

  const edges: Edge[] = []
  const seenEdgeIds = new Set<string>()
  for (const item of rawEdges) {
    const edge = sanitizeEdge(item, seenNodeIds)
    if (edge && !seenEdgeIds.has(edge.id)) {
      seenEdgeIds.add(edge.id)
      edges.push(edge)
    }
  }

  return { ...currentState, nodes, edges }
}

export const createWorkspace = (
  name: string,
  initial: Workspace = { nodes: [], edges: [] },
  options: WorkspaceOptions = {},
) => create<WorkspaceStore>()(persist((set) => ({
  ...initial,
  onNodesChange: (changes) => {
    const removedIds: string[] = []
    set(({ nodes, edges }) => {
      const updated = applyNodeChanges(changes, nodes)
      const ids = new Set(updated.map(({ id }) => id))
      const hasRemoval = changes.some(({ type }) => type === 'remove')
      if (hasRemoval) {
        for (const node of nodes) {
          if (!ids.has(node.id)) removedIds.push(node.id)
        }
      }
      return {
        nodes: updated,
        edges: hasRemoval
          ? edges.filter(({ source, target }) => ids.has(source) && ids.has(target))
          : edges,
      }
    })
    if (removedIds.length > 0) options.onRemoveNodes?.(removedIds)
  },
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
      id: createId(), type: 'agent', position, data: { ...agent, capabilities: [...agent.capabilities] }, selected: true,
    }],
    edges: edges.map((edge) => edge.selected ? { ...edge, selected: false } : edge),
  })),
  editAgent: (id, patch) => set(({ nodes }) => ({
    nodes: nodes.map((node) => node.id === id ? { ...node, data: { ...node.data, ...patch } } : node),
  })),
  editEdge: (id, label) => set(({ edges }) => ({
    edges: edges.map((edge) => edge.id === id ? { ...edge, label } : edge),
  })),
  removeAgent: (id) => {
    let removed = false
    set(({ nodes, edges }) => {
      const remaining = nodes.filter((node) => node.id !== id)
      removed = remaining.length !== nodes.length
      return {
        nodes: remaining,
        edges: edges.filter(({ source, target }) => source !== id && target !== id),
      }
    })
    if (removed) options.onRemoveNodes?.([id])
  },
  removeEdge: (id) => set(({ edges }) => ({ edges: edges.filter((edge) => edge.id !== id) })),
}), {
  name,
  storage: createJSONStorage(() => safeLocalStorage),
  merge: mergeWorkspaceState,
  partialize: ({ nodes, edges }): Workspace => ({
    nodes: nodes.map(({ id, type, position, data }) => ({ id, type, position, data })),
    edges: edges.map(({ id, source, target, sourceHandle, targetHandle, label }) => ({
      id, source, target, sourceHandle, targetHandle, label, ...connectionStyle,
    })),
  }),
}))

export type WorkspaceHook = ReturnType<typeof createWorkspace>
