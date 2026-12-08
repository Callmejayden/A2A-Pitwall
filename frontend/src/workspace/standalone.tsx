import { ReactFlowProvider } from '@xyflow/react'
import { createRoot } from 'react-dom/client'
import { Editor } from './Editor'
import { createWorkspace } from './workspace'
import '@xyflow/react/dist/style.css'
import '../style.css'
import './workspace.css'

const useWorkspace = createWorkspace('nodal-editor-v1')

createRoot(document.getElementById('root')!).render(
  <ReactFlowProvider>
    <div className="app">
      <header className="topbar"><h1>Graph editor</h1><a className="workspace-nav" href="./">Pitwall demo</a></header>
      <Editor useWorkspace={useWorkspace} />
    </div>
  </ReactFlowProvider>,
)
