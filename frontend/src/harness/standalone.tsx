import { createRoot } from 'react-dom/client'
import { Cpu } from 'lucide-react'
import { createId, readSessionItem, writeSessionItem } from '../ui/storage'
import { Topbar } from '../ui/Topbar'
import { HarnessPanel, type HarnessGraph } from './HarnessPanel'
import '../style.css'
import './harness.css'

const storageKey = 'nodal-standalone-harness'
const nodeId = readSessionItem(storageKey) ?? `standalone-${createId()}`
writeSessionItem(storageKey, nodeId)

const graph: HarnessGraph = {
  nodes: [{ id: nodeId, name: 'Local assistant', role: 'Assistant', description: '' }],
  edges: [],
}

createRoot(document.getElementById('root')!).render(
  <div className="app">
    <Topbar active="harness" />
    <main id="workspace-main" className="standalone-main" tabIndex={-1}>
      <section className="workspace-header">
        <div className="workspace-heading">
          <span className="workspace-icon"><Cpu size={24} aria-hidden="true" /></span>
          <div><h1>Local harness</h1><p>Test a model and inspect its request trace</p></div>
        </div>
      </section>
      <div className="standalone-harness">
        <HarnessPanel nodeId={nodeId} readGraph={() => graph} />
      </div>
    </main>
  </div>,
)
