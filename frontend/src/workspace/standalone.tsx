import { ReactFlowProvider } from '@xyflow/react'
import { Suspense, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { Boxes } from 'lucide-react'
import { useSetup } from '../agent-setup/configuration'
import { ErrorBoundary } from '../ui/ErrorBoundary'
import { lazyRetry } from '../ui/lazyRetry'
import { Topbar } from '../ui/Topbar'
import { useAgentNavigation } from '../ui/useAgentNavigation'
import { Editor } from './Editor'
import { createWorkspace } from './workspace'
import '@xyflow/react/dist/style.css'
import '../style.css'
import './workspace.css'

const WorkspaceAgentSetup = lazyRetry(() => import('../agent-setup/WorkspaceAgentSetup'))

const workspaceKey = 'nodal-editor-v1'
const useWorkspace = createWorkspace(workspaceKey, undefined, {
  onRemoveNodes: (ids) => ids.forEach((id) => useSetup.getState().remove(`${workspaceKey}:${id}`)),
})

function StandaloneEditor() {
  const { agentId, openAgent, closeAgent, clearAgent } = useAgentNavigation()
  const setupNode = useWorkspace((state) => state.nodes.find((node) => node.id === agentId))

  useEffect(() => {
    if (agentId !== null && !setupNode) clearAgent()
  }, [agentId, setupNode, clearAgent])

  if (setupNode) {
    return (
      <ErrorBoundary
        key={setupNode.id}
        onReset={() => { WorkspaceAgentSetup.reset(); closeAgent() }}
        onUnmountWithError={WorkspaceAgentSetup.reset}
      >
        <Suspense fallback={<p role="status">Opening agent setup…</p>}>
          <WorkspaceAgentSetup workspaceKey={workspaceKey} useWorkspace={useWorkspace}
            node={setupNode} close={closeAgent} />
        </Suspense>
      </ErrorBoundary>
    )
  }
  return (
    <div className="app">
      <Topbar active="editor" />
      <main id="workspace-main" tabIndex={-1} className="workspace-main">
        <section className="workspace-header">
          <div className="workspace-heading">
            <span className="workspace-icon"><Boxes size={24} aria-hidden="true" /></span>
            <div><h1>Graph editor</h1><p>Design and save an agent network</p></div>
          </div>
        </section>
        <Editor useWorkspace={useWorkspace} openAgent={openAgent} />
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<ReactFlowProvider><StandaloneEditor /></ReactFlowProvider>)
