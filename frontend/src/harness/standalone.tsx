import { createRoot } from 'react-dom/client'
import { Cpu } from 'lucide-react'
import { Topbar } from '../ui/Topbar'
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
    <Topbar active="harness" />
    <section className="workspace-header">
      <div className="workspace-heading">
        <span className="workspace-icon"><Cpu size={24} aria-hidden="true" /></span>
        <div><h1>Local harness</h1><p>Test a model and inspect its request trace</p></div>
      </div>
    </section>
    <main id="workspace-main" className="standalone-harness" tabIndex={-1}>
      <HarnessPanel nodeId={nodeId} readGraph={() => graph} />
    </main>
  </div>,
)
