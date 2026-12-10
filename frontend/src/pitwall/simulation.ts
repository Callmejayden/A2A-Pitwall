import { createStore } from 'zustand/vanilla'

type Status = 'running' | 'complete'
type Event = { message: string; elapsedMs: number; kind: 'task' | 'send' | 'review' | 'reply' | 'result' }
type RunSummary = {
  agent: string
  delegated: number
  received: number
  takeaway: string
  evidence?: string
}

export const demoQuestion = 'Can we stay out for five more laps?'

const MAX_ROUTES = 20
const fuelRemaining = 11.4
const fuelPerLap = 2.5
const fullLaps = Math.floor(fuelRemaining / fuelPerLap)
const fuelEvidence = `${fuelRemaining} L left · ${fuelPerLap} L per lap`
const pitRecommendation = `Pit within ${fullLaps} laps.`

const sampleResults: Partial<Record<string, string>> = {
  engineer: 'The driver asked for a five-lap fuel check.',
  telemetry: 'Last lap: 1:42.8, 0.6 seconds slower than the stint best.',
  strategy: `${fuelEvidence}. ${pitRecommendation}`,
}

type SimulationGraph = {
  nodes: { id: string; data: { name: string; kind: string } }[]
  edges: { id: string; source: string; target: string }[]
}

type Simulation = {
  summary: RunSummary | null
  running: boolean
  phase: 'Request received' | 'Delegating tasks' | 'Reviewing data' | 'Reading replies' | null
  events: Event[]
  agents: Record<string, Status>
  links: Record<string, Status>
  run: (workspace: SimulationGraph, startId: string) => Promise<void>
  cancel: () => void
  clear: () => void
}

let runToken = 0
let pendingTimer: ReturnType<typeof setTimeout> | null = null
let pendingCancel: (() => void) | null = null

function clearPendingTimer() {
  if (pendingTimer !== null) {
    clearTimeout(pendingTimer)
    pendingTimer = null
  }
  if (pendingCancel) {
    const finish = pendingCancel
    pendingCancel = null
    finish()
  }
}

function wait(ms: number, token: number): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    if (token !== runToken) {
      resolve(false)
      return
    }
    pendingCancel = () => resolve(false)
    pendingTimer = setTimeout(() => {
      pendingTimer = null
      pendingCancel = null
      resolve(token === runToken)
    }, ms)
  })
}

export const simulation = createStore<Simulation>((set, get) => ({
  running: false,
  summary: null,
  phase: null,
  events: [],
  agents: {},
  links: {},
  cancel: () => {
    runToken += 1
    clearPendingTimer()
    if (get().running) {
      set({ running: false, phase: null, events: [], agents: {}, links: {}, summary: null })
    }
  },
  clear: () => {
    if (!get().running) set({ events: [], agents: {}, links: {}, summary: null })
  },
  run: async ({ nodes, edges }, startId) => {
    const start = nodes.find((node) => node.id === startId)
    if (!start || get().running) return
    const token = ++runToken
    clearPendingTimer()

    const targets = new Map(nodes.map(({ id, data }) => [id, data]))
    const startName = start.data.name.trim() || 'Untitled agent'
    const targetName = (id: string) => targets.get(id)?.name.trim() || 'Untitled agent'
    const allRoutes = edges.filter(({ source, target }) => source === startId && targets.has(target))
    const routes = allRoutes.slice(0, MAX_ROUTES)
    const truncatedCount = allRoutes.length - routes.length
    const startedAt = performance.now()
    function log(kind: Event['kind'], message: string) {
      if (token !== runToken) return
      const elapsedMs = Math.round(performance.now() - startedAt)
      set(({ events }) => ({ events: [...events, { message, elapsedMs, kind }] }))
    }

    const summary: RunSummary = { agent: startName, delegated: routes.length, received: 0, takeaway: '' }
    set({ running: true, phase: 'Request received', summary, events: [], agents: { [startId]: 'running' }, links: {} })
    log('task', `${startName} received the driver’s question`)
    if (truncatedCount > 0) {
      log('task', `Simulating first ${MAX_ROUTES} of ${allRoutes.length} outgoing routes (${truncatedCount} omitted)`)
    }
    if (!(await wait(600, token))) return

    if (routes.length > 0) set({ phase: 'Delegating tasks' })
    for (const { id, target } of routes) {
      log('send', `${startName} → ${targetName(target)} · Sent the driver’s request`)
      set(({ agents, links }) => ({
        agents: { ...agents, [target]: 'running' }, links: { ...links, [id]: 'running' },
      }))
    }

    if (!(await wait(600, token))) return
    set({ phase: 'Reviewing data' })
    if (routes.length === 0) log('review', `${startName} · Reviewed the request directly`)
    for (const { target } of routes) {
      log('review', `${targetName(target)} · Reviewing the request`)
    }
    if (!(await wait(950, token))) return
    if (routes.length > 0) set({ phase: 'Reading replies' })
    for (const { id, target } of routes) {
      const kind = targets.get(target)?.kind ?? ''
      const result = Object.hasOwn(sampleResults, kind) ? sampleResults[kind] : undefined
      log('reply', `${targetName(target)} → ${startName} · ${result ?? 'Sample task received and reviewed.'}`)
      set(({ agents, links }) => ({
        agents: { ...agents, [target]: 'complete' }, links: { ...links, [id]: 'complete' },
      }))
    }

    if (routes.length > 0) {
      set({ summary: { ...summary, received: routes.length } })
      if (!(await wait(650, token))) return
      log('review', `${startName} · Reviewed ${routes.length} sample ${routes.length === 1 ? 'reply' : 'replies'}`)
    } else {
      const result = Object.hasOwn(sampleResults, start.data.kind) ? sampleResults[start.data.kind] : undefined
      log('result', `${startName} · ${result ?? 'Sample task received and reviewed.'}`)
    }
    log('result', `${startName} completed the simulation`)
    const hasStrategy = start.data.kind === 'strategy' || routes.some(({ target }) => targets.get(target)?.kind === 'strategy')
    const takeaway = hasStrategy ? pitRecommendation : 'No fuel estimate in this run.'
    if (token !== runToken) return
    set(({ agents }) => ({
      running: false,
      phase: null,
      summary: { ...summary, received: routes.length, takeaway, evidence: hasStrategy ? fuelEvidence : undefined },
      agents: { ...agents, [startId]: 'complete' },
    }))
  },
}))
