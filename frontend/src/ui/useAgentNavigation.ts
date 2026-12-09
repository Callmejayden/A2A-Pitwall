import { useEffect, useState } from 'react'

function selectedAgent() {
  return new URL(window.location.href).searchParams.get('agent')
}

export function useAgentNavigation() {
  const [agentId, setAgentId] = useState(selectedAgent)

  useEffect(() => {
    function syncLocation() {
      setAgentId(selectedAgent())
    }
    window.addEventListener('popstate', syncLocation)
    return () => window.removeEventListener('popstate', syncLocation)
  }, [])

  function openAgent(id: string) {
    if (id === agentId) return
    const url = new URL(window.location.href)
    url.searchParams.set('agent', id)
    window.history.pushState({ ...window.history.state, nodalAgentSetup: true }, '', url)
    setAgentId(id)
  }

  function closeAgent() {
    if (window.history.state?.nodalAgentSetup) {
      window.history.back()
      return
    }
    const url = new URL(window.location.href)
    url.searchParams.delete('agent')
    window.history.replaceState(window.history.state, '', url)
    setAgentId(null)
  }

  return { agentId, openAgent, closeAgent }
}
