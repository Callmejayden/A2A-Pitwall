import { useCallback, useEffect, useRef, useState } from 'react'

type AgentHistoryState = {
  nodalAgentSetup?: boolean
  nodalAgentSteps?: number
  [key: string]: unknown
}

function selectedAgent() {
  return new URL(window.location.href).searchParams.get('agent')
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

export function useAgentNavigation() {
  const [agentId, setAgentId] = useState(selectedAgent)
  const stepsRef = useRef(historySteps())
  const closingRef = useRef(false)
  const hadAgentRef = useRef(Boolean(agentId))

  const clearAgent = useCallback(() => {
    closingRef.current = false
    stepsRef.current = 0
    stripAgentFromUrl(false)
    setAgentId(null)
  }, [])

  useEffect(() => {
    function syncLocation() {
      const current = selectedAgent()
      if (closingRef.current) {
        closingRef.current = false
        if (current !== null) {
          stripAgentFromUrl(true)
          stepsRef.current = 0
          setAgentId(null)
          return
        }
      }
      stepsRef.current = historySteps()
      setAgentId(current)
    }

    function trackHashNavigation() {
      if (selectedAgent() === null) return
      const state = window.history.state as AgentHistoryState | null
      if (typeof state?.nodalAgentSteps === 'number') {
        stepsRef.current = state.nodalAgentSteps
        return
      }
      const nextSteps = stepsRef.current + 1
      stepsRef.current = nextSteps
      window.history.replaceState({ nodalAgentSetup: true, nodalAgentSteps: nextSteps }, '', window.location.href)
    }

    window.addEventListener('popstate', syncLocation)
    window.addEventListener('hashchange', trackHashNavigation)
    return () => {
      window.removeEventListener('popstate', syncLocation)
      window.removeEventListener('hashchange', trackHashNavigation)
    }
  }, [])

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

  const openAgent = useCallback((id: string) => {
    if (id === selectedAgent()) return
    const url = new URL(window.location.href)
    const alreadyInSetup = url.searchParams.has('agent')
    url.searchParams.set('agent', id)
    url.hash = ''
    const rawState = window.history.state
    const baseState = rawState && typeof rawState === 'object' ? (rawState as AgentHistoryState) : {}
    if (alreadyInSetup) {
      const steps = historySteps()
      stepsRef.current = steps
      window.history.replaceState({ ...baseState, nodalAgentSetup: true, nodalAgentSteps: steps }, '', url)
    } else {
      stepsRef.current = 1
      window.history.pushState({ ...baseState, nodalAgentSetup: true, nodalAgentSteps: 1 }, '', url)
    }
    setAgentId(id)
  }, [])

  const closeAgent = useCallback(() => {
    const steps = historySteps() || stepsRef.current
    if (steps > 0 && window.history.length > steps) {
      closingRef.current = true
      stepsRef.current = 0
      window.history.go(-steps)
      return
    }
    stripAgentFromUrl(true)
    setAgentId(null)
  }, [])

  return { agentId, openAgent, closeAgent, clearAgent }
}
