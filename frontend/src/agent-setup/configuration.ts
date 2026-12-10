import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'
import { isRecord, safeLocalStorage, UNSAFE_KEYS } from '../ui/storage'

export type McpServer = { id: string; kind: 'mcp'; name: string; endpoint: string }
export type Tool = { id: string; kind: 'tool'; name: string; description: string; serverId: string }
export type Resource = McpServer | Tool
export type Position = { x: number; y: number }

export type AgentSetupDraft = {
  configuration: { model: string; instructions: string; resources: Resource[] }
  positions: Record<string, Position>
}

export const initialDraft: AgentSetupDraft = {
  configuration: {
    model: '',
    instructions: '',
    resources: [
      { id: 'mcp-plan', kind: 'mcp', name: 'MCP server', endpoint: '' },
      { id: 'tool-plan', kind: 'tool', name: 'Tool', description: '', serverId: 'mcp-plan' },
    ],
  },
  positions: {
    agent: { x: 0, y: 114 },
    model: { x: 258, y: 0 },
    instructions: { x: 258, y: 114 },
    'mcp-plan': { x: 258, y: 228 },
    'tool-plan': { x: 515, y: 228 },
  },
}

const RESERVED_IDS = new Set(['agent', 'model', 'instructions'])

function sanitizePosition(value: unknown): Position | null {
  if (!isRecord(value)) return null
  if (typeof value.x !== 'number' || !Number.isFinite(value.x)) return null
  if (typeof value.y !== 'number' || !Number.isFinite(value.y)) return null
  return { x: value.x, y: value.y }
}

function sanitizeResources(value: unknown): Resource[] {
  if (!Array.isArray(value)) return initialDraft.configuration.resources
  const seen = new Set<string>()
  const parsed: Resource[] = []
  for (const item of value) {
    if (
      !isRecord(item)
      || typeof item.id !== 'string'
      || !item.id.trim()
      || RESERVED_IDS.has(item.id)
      || UNSAFE_KEYS.has(item.id)
      || seen.has(item.id)
    ) {
      continue
    }
    if (item.kind === 'mcp') {
      seen.add(item.id)
      parsed.push({
        id: item.id,
        kind: 'mcp',
        name: typeof item.name === 'string' ? item.name : 'MCP server',
        endpoint: typeof item.endpoint === 'string' ? item.endpoint : '',
      })
    } else if (item.kind === 'tool') {
      seen.add(item.id)
      parsed.push({
        id: item.id,
        kind: 'tool',
        name: typeof item.name === 'string' ? item.name : 'Tool',
        description: typeof item.description === 'string' ? item.description : '',
        serverId: typeof item.serverId === 'string' ? item.serverId : '',
      })
    }
  }
  const serverIds = new Set(parsed.filter((item) => item.kind === 'mcp').map((item) => item.id))
  return parsed.map((item) =>
    item.kind === 'tool' && item.serverId && !serverIds.has(item.serverId)
      ? { ...item, serverId: '' }
      : item)
}

function sanitizeDraft(value: unknown): AgentSetupDraft {
  if (!isRecord(value) || !isRecord(value.configuration)) return initialDraft
  const config = value.configuration
  const resources = sanitizeResources(config.resources)
  const positions: Record<string, Position> = {
    agent: initialDraft.positions.agent,
    model: initialDraft.positions.model,
    instructions: initialDraft.positions.instructions,
  }
  if (!Array.isArray(config.resources)) {
    positions['mcp-plan'] = initialDraft.positions['mcp-plan']
    positions['tool-plan'] = initialDraft.positions['tool-plan']
  }
  if (isRecord(value.positions)) {
    for (const [id, rawPos] of Object.entries(value.positions)) {
      if (UNSAFE_KEYS.has(id)) continue
      const pos = sanitizePosition(rawPos)
      if (pos) positions[id] = pos
    }
  } else {
    Object.assign(positions, initialDraft.positions)
  }
  return {
    configuration: {
      model: typeof config.model === 'string' ? config.model : '',
      instructions: typeof config.instructions === 'string' ? config.instructions : '',
      resources,
    },
    positions,
  }
}

type SetupStore = {
  drafts: Record<string, AgentSetupDraft>
  update: (key: string, change: (draft: AgentSetupDraft) => AgentSetupDraft) => void
  remove: (key: string) => void
}

export const useSetup = create<SetupStore>()(persist((set) => ({
  drafts: {},
  update: (key, change) => set(({ drafts }) => ({
    drafts: { ...drafts, [key]: change(Object.hasOwn(drafts, key) ? drafts[key] : initialDraft) },
  })),
  remove: (key) => set(({ drafts }) => {
    if (!Object.hasOwn(drafts, key)) return { drafts }
    const next = { ...drafts }
    delete next[key]
    return { drafts: next }
  }),
}), {
  name: 'nodal-agent-setups-v1',
  storage: createJSONStorage(() => safeLocalStorage),
  partialize: ({ drafts }) => ({ drafts }),
  merge: (persisted, current) => {
    if (!isRecord(persisted) || !isRecord(persisted.drafts)) return current
    const drafts: Record<string, AgentSetupDraft> = {}
    for (const [key, rawDraft] of Object.entries(persisted.drafts)) {
      if (UNSAFE_KEYS.has(key)) continue
      drafts[key] = sanitizeDraft(rawDraft)
    }
    return { ...current, drafts }
  },
}))
