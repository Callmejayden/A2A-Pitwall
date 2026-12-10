import { useCallback, useEffect, useRef, useState } from 'react'

type AgentHistoryState = {
  nodalAgentSetup?: boolean
  nodalAgentSteps?: number
  [key: string]: unknown
}

function selectedAgent() {
  return new URL(window.location.href).searchParams.get('agent')
}

function isAgentSetupState(state: unknown): state is AgentHistoryState {
  if (!state || typeof state !== 'object') return false
  const record = state as AgentHistoryState
  return record.nodalAgentSetup === true
    && typeof record.nodalAgentSteps === 'number'
    && record.nodalAgentSteps >= 0
}

function historySteps(): number {
  const state = window.history.state as AgentHistoryState | null
  return typeof state?.nodalAgentSteps === 'number' && state.nodalAgentSteps > 0 ? state.nodalAgentSteps : 0
}

function stripAgentFromUrl(clearHash = false) {
  const url = new URL(window.location.href)
  const hadAgent = url.searchParams.has('agent')
  url.searchParams.delete('agent')
  if (clearHash) url.hash = ''
  const rawState = window.history.state
  const nextState = rawState && typeof rawState === 'object'
    ? { ...(rawState as AgentHistoryState), nodalAgentSetup: false, nodalAgentSteps: 0 }
    : null
  if (hadAgent || (clearHash && window.location.hash)) {
    window.history.replaceState(nextState, '', url)
  }
}

function stampAgentSetupState(steps: number) {
  const rawState = window.history.state
  const baseState = rawState && typeof rawState === 'object' ? (rawState as AgentHistoryState) : {}
  window.history.replaceState({ ...baseState, nodalAgentSetup: true, nodalAgentSteps: steps }, '', window.location.href)
}

export function useAgentNavigation() {
  const [agentId, setAgentId] = useState(selectedAgent)
  const currentAgentRef = useRef<string | null>(agentId)
  const stepsRef = useRef(historySteps())
  const closingRef = useRef(false)
  const pendingOpenRef = useRef<string | null>(null)
  const hadAgentRef = useRef(Boolean(agentId))

  const clearAgent = useCallback(() => {
    closingRef.current = false
    pendingOpenRef.current = null
    stepsRef.current = 0
    currentAgentRef.current = null
    stripAgentFromUrl(false)
    setAgentId(null)
  }, [])

  const openAgent = useCallback((id: string) => {
    if (closingRef.current) {
      pendingOpenRef.current = id
      return
    }
    if (id === currentAgentRef.current && id === selectedAgent()) return
    const url = new URL(window.location.href)
    const alreadyInSetup = Boolean(url.searchParams.get('agent'))
    url.searchParams.set('agent', id)
    url.hash = ''
    const rawState = window.history.state
    const baseState = rawState && typeof rawState === 'object' ? (rawState as AgentHistoryState) : {}
    if (alreadyInSetup) {
      const steps = historySteps() || stepsRef.current
      stepsRef.current = steps
      window.history.replaceState({ ...baseState, nodalAgentSetup: true, nodalAgentSteps: steps }, '', url)
    } else {
      stepsRef.current = 1
      window.history.pushState({ ...baseState, nodalAgentSetup: true, nodalAgentSteps: 1 }, '', url)
    }
    currentAgentRef.current = id
    setAgentId(id)
  }, [])

  const closeAgent = useCallback(() => {
    pendingOpenRef.current = null
    if (closingRef.current) return
    const steps = historySteps() || stepsRef.current
    if (steps > 0 && window.history.length > steps) {
      closingRef.current = true
      stepsRef.current = 0
      currentAgentRef.current = null
      setAgentId(null)
      window.history.go(-steps)
      return
    }
    stepsRef.current = 0
    currentAgentRef.current = null
    stripAgentFromUrl(true)
    setAgentId(null)
  }, [])

  useEffect(() => {
    if (selectedAgent() !== null && !isAgentSetupState(window.history.state)) {
      stepsRef.current = 0
      stampAgentSetupState(0)
    }

    function syncLocation() {
      const next = selectedAgent()
      if (closingRef.current) {
        closingRef.current = false
        const pendingId = pendingOpenRef.current
        pendingOpenRef.current = null
        if (next !== null) {
          stripAgentFromUrl(true)
        }
        stepsRef.current = 0
        currentAgentRef.current = null
        if (pendingId !== null) {
          openAgent(pendingId)
          return
        }
        setAgentId(null)
        return
      }
      if (next !== null && next === currentAgentRef.current && !isAgentSetupState(window.history.state)) {
        const nextSteps = stepsRef.current > 0 ? stepsRef.current + 1 : 0
        stepsRef.current = nextSteps
        stampAgentSetupState(nextSteps)
        return
      }
      stepsRef.current = historySteps()
      currentAgentRef.current = next
      setAgentId(next)
    }

    function trackHashNavigation() {
      if (closingRef.current) return
      if (selectedAgent() === null) return
      const state = window.history.state
      if (isAgentSetupState(state)) {
        stepsRef.current = state.nodalAgentSteps ?? 0
        return
      }
      const nextSteps = stepsRef.current > 0 ? stepsRef.current + 1 : 0
      stepsRef.current = nextSteps
      stampAgentSetupState(nextSteps)
    }

    window.addEventListener('popstate', syncLocation)
    window.addEventListener('hashchange', trackHashNavigation)
    return () => {
      window.removeEventListener('popstate', syncLocation)
      window.removeEventListener('hashchange', trackHashNavigation)
    }
  }, [openAgent])

  useEffect(() => {
    if (agentId) {
      hadAgentRef.current = true
      return
    }
    if (hadAgentRef.current) {
      hadAgentRef.current = false
      const main = document.getElementById('workspace-main')
      if (main instanceof HTMLElement) main.focus()
    }
  }, [agentId])

  return { agentId, openAgent, closeAgent, clearAgent }
}
