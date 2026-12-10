import type { AgentNode } from '../workspace/graph'
import type { WorkspaceHook } from '../workspace/workspace'
import { AgentSetup } from './AgentSetup'

export default function WorkspaceAgentSetup({ workspaceKey, useWorkspace, node, close }: {
  workspaceKey: string
  useWorkspace: WorkspaceHook
  node: AgentNode
  close: () => void
}) {
  return (
    <AgentSetup key={node.id} agent={{ id: node.id, ...node.data }} draftKey={`${workspaceKey}:${node.id}`}
      close={close} readGraph={() => {
        const { nodes, edges } = useWorkspace.getState()
        return {
          nodes: nodes.map(({ id, data: { name, role, description } }) => ({ id, name, role, description })),
          edges: edges.map(({ source, target }) => ({ source, target })),
        }
      }} />
  )
}
