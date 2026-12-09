import { create } from 'zustand'
import { persist } from 'zustand/middleware'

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

type SetupStore = {
  drafts: Record<string, AgentSetupDraft>
  update: (key: string, change: (draft: AgentSetupDraft) => AgentSetupDraft) => void
}

export const useSetup = create<SetupStore>()(persist((set) => ({
  drafts: {},
  update: (key, change) => set(({ drafts }) => ({
    drafts: { ...drafts, [key]: change(drafts[key] ?? initialDraft) },
  })),
}), {
  name: 'nodal-agent-setups-v1',
  partialize: ({ drafts }) => ({ drafts }),
}))
