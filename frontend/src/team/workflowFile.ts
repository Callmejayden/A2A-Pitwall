export type Stage = { otherwise?: string; instruction: string; contains: string; agents: string[] }

type WorkflowFile = { name: string; task: string; stages: Stage[] }

const isText = (value: unknown, limit: number): value is string =>
  typeof value === 'string' && value.length <= limit

export async function readWorkflowFile(file: File): Promise<WorkflowFile> {
  if (file.size > 300_000) throw Error('The workflow file is too large.')
  const { version, name, task, stages } = JSON.parse(await file.text()) ?? {}
  if (version !== 1 || !isText(name, 100) || !name.trim() || !isText(task, 8000) ||
      !task.trim() || !Array.isArray(stages) || stages.length < 1 || stages.length > 8) {
    throw Error('Choose a valid Nodal workflow file.')
  }
  const steps = stages.map(stage => {
    if (!stage || !Array.isArray(stage.agents) || stage.agents.length < 1 || stage.agents.length > 3 ||
        !stage.agents.every((agent: unknown) => isText(agent, 80) && agent.trim()) ||
        !isText(stage.instruction, 1500) || !isText(stage.contains, 160) ||
        !isText(stage.otherwise ?? '', 80)) {
      throw Error('A step in this workflow file is invalid.')
    }
    return { agents: stage.agents, instruction: stage.instruction, contains: stage.contains, otherwise: stage.otherwise }
  })
  return { name, task, stages: steps }
}

export function downloadWorkflow(workflow: WorkflowFile) {
  const blob = new Blob([JSON.stringify({ version: 1, ...workflow }, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'nodal-workflow.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
