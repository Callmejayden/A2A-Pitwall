import { createRoot } from 'react-dom/client'
import { HarnessPanel, type HarnessGraph } from './HarnessPanel'
import '../style.css'
import './harness.css'

const storageKey = 'nodal-standalone-harness'
const nodeId = sessionStorage.getItem(storageKey) ?? `standalone-${crypto.randomUUID()}`
sessionStorage.setItem(storageKey, nodeId)

const graph: HarnessGraph = {
  nodes: [{ id: nodeId, name: 'Local assistant', role: 'Assistant', description: '' }],
  edges: [],
}

createRoot(document.getElementById('root')!).render(
  <div className="app">
    <header className="topbar">
      <h1>Local harness</h1>
      <a className="workspace-nav" href="./">Pitwall demo</a>
    </header>
    <div className="standalone-harness">
      <HarnessPanel nodeId={nodeId} readGraph={() => graph} />
    </div>
  </div>,
)
