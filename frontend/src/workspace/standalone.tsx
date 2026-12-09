import { ReactFlowProvider } from '@xyflow/react'
import { lazy, Suspense, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Editor } from './Editor'
import { createWorkspace } from './workspace'
import '@xyflow/react/dist/style.css'
import '../style.css'
import './workspace.css'

const WorkspaceAgentSetup = lazy(() => import('../agent-setup/WorkspaceAgentSetup'))

const workspaceKey = 'nodal-editor-v1'
const useWorkspace = createWorkspace(workspaceKey)

function StandaloneEditor() {
  const [setupId, setSetupId] = useState<string | null>(null)
  const setupNode = useWorkspace((state) => state.nodes.find((node) => node.id === setupId))
  if (setupNode) {
    return (
      <Suspense fallback={<p role="status">Opening agent setup…</p>}>
        <WorkspaceAgentSetup workspaceKey={workspaceKey} useWorkspace={useWorkspace}
          node={setupNode} close={() => setSetupId(null)} />
      </Suspense>
    )
  }
  return (
    <div className="app">
      <header className="topbar"><h1>Graph editor</h1><a className="workspace-nav" href="./">Pitwall demo</a></header>
      <Editor useWorkspace={useWorkspace} openAgent={setSetupId} />
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<ReactFlowProvider><StandaloneEditor /></ReactFlowProvider>)
