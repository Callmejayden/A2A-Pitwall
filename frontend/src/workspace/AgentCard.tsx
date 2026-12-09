import { Handle, Position, type NodeProps } from '@xyflow/react'
import { Activity, Bot, Flag, Headphones } from 'lucide-react'
import { memo } from 'react'
import type { AgentNode } from './graph'

export const agentIcons = { engineer: Headphones, telemetry: Activity, strategy: Flag, custom: Bot }

export const AgentCard = memo(function AgentCard({ data, selected, status }: NodeProps<AgentNode> & { status?: 'running' | 'complete' }) {
  const Icon = agentIcons[data.kind]
  return (
    <article data-kind={data.kind} className={`agent ${selected ? 'is-selected' : ''}`}>
      <Handle type="target" position={Position.Left} aria-label="Incoming connection" />
      <div className="agent-body">
        <span className={`agent-icon ${data.kind}`}><Icon size={19} aria-hidden="true" /></span>
        <div><strong>{data.name || 'Untitled agent'}</strong><small>{data.role || 'Agent'}</small></div>
      </div>
      <div className="agent-footer">
        <span className={`status ${status || 'idle'}`}><i />{status === 'complete' ? 'Completed' : status === 'running' ? 'Running' : 'Idle'}</span>
        <span className="mono">A2A</span>
      </div>
      <Handle type="source" position={Position.Right} aria-label="Outgoing connection" />
    </article>
  )
})
