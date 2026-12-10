import { Handle, Position, type NodeProps } from '@xyflow/react'
import { Bot, type LucideIcon } from 'lucide-react'
import { memo } from 'react'
import type { AgentNode } from './graph'

export type AgentIcons = Record<string, LucideIcon>
export type AgentStatus = 'idle' | 'running' | 'complete'

export function agentIcon(kind: string, icons?: AgentIcons): LucideIcon {
  return icons && Object.hasOwn(icons, kind) ? icons[kind] : Bot
}

export const AgentCard = memo(function AgentCard({
  data,
  selected,
  status,
  icons,
}: NodeProps<AgentNode> & { status?: AgentStatus; icons?: AgentIcons }) {
  const Icon = agentIcon(data.kind, icons)
  return (
    <article data-kind={data.kind} className={`agent ${selected ? 'is-selected' : ''}`}>
      <Handle type="target" position={Position.Left} aria-label="Incoming connection" />
      <div className="agent-body">
        <span className={`agent-icon ${data.kind}`}><Icon size={19} aria-hidden="true" /></span>
        <div><strong>{data.name || 'Untitled agent'}</strong><small>{data.role || 'Agent'}</small></div>
      </div>
      <div className="agent-footer">
        {status && (
          <span className={`status ${status}`}>
            <i aria-hidden="true" />
            {status === 'complete' ? 'Completed' : status === 'running' ? 'Running' : 'Idle'}
          </span>
        )}
        <span className="mono">A2A</span>
      </div>
      <Handle type="source" position={Position.Right} aria-label="Outgoing connection" />
    </article>
  )
})
