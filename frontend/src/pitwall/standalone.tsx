import { ReactFlowProvider } from '@xyflow/react'
import { createRoot } from 'react-dom/client'
import { PitwallApp } from './PitwallApp'
import '@xyflow/react/dist/style.css'
import '../style.css'
import '../workspace/workspace.css'
import './activity.css'

createRoot(document.getElementById('root')!).render(<ReactFlowProvider><PitwallApp /></ReactFlowProvider>)
