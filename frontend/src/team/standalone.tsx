import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { downloadWorkflow, readWorkflowFile, type Stage } from './workflowFile'
import { ModelCatalog } from '../harness/ModelCatalog'
import { Topbar } from '../ui/Topbar'
import '../style.css'
import '../workflows/workflows.css'
import './team.css'

type Group = 'skills' | 'tools' | 'mcp'
type Agent = {name:string; instructions:string; revision:string; settings:Record<Group,string[]> & {model:string}; options:Record<Group,string[]>}
type Exchange = { kind: string; ms: number; text: string; sender?: string; target?: string; requestId?: string }
type SharedWorkflow = {name:string; revision:number; task:string; stages:Stage[]}
const fresh = (): Stage => ({instruction:'', contains:'', agents:['publisher']})
const starters = [
  {name:'Sequential handoff', task:'Summarize the latest lap and publish the finding.', stages:[{...fresh(), agents:['pace-analyst']}, fresh()]},
  {name:'Coordinator and specialist', task:'Check fuel range', stages:[{...fresh(), contains:'fuel', agents:['fuel-analyst'], otherwise:'pace-analyst'}]},
  {name:'Parallel team review', task:'Review this stint from both perspectives.', stages:[{...fresh(), agents:['fuel-analyst','pace-analyst']}]},
]
const endpoint = '/api/workflows/team/agents'
async function request(url:string, init?:RequestInit) {
  const response = await fetch(url, init)
  if (!response.headers.get('content-type')?.includes('application/json')) throw Error('Start the local workflow host, then reload this page.')
  const value = await response.json()
  if (!response.ok) throw Error(value.error || 'Request failed')
  return value
}

async function execute(task: string, stages: Stage[], onEvent: (event: Exchange) => void) {
  const response = await fetch('/api/workflows/custom', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task, stages }),
    signal: AbortSignal.timeout(190_000),
  })
  if (!response.ok || !response.body || !response.headers.get('content-type')?.includes('application/x-ndjson')) {
    throw Error('Check the workflow host and selected agents, then retry.')
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  let failedExchange = ''
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) break
      const lines = (buffer + chunk.value).split('\n')
      buffer = lines.pop() ?? ''
      for (const line of lines) {
        const event: Exchange = JSON.parse(line)
        onEvent(event)
        if (event.kind === 'exchange_error') failedExchange = event.text
        if (event.kind === 'failed') throw Error(failedExchange || event.text)
        if (event.kind === 'complete') return event.text
      }
    }
    throw Error('The connection ended before the result arrived.')
  } finally {
    await reader.cancel().catch(() => {})
  }
}

function Team() {
  const [list, listAgents] = useState<{agents:string[]; available:string[]}>({agents:[],available:[]})
  const [newAgent, setNewAgent] = useState({name:'',model:'',instructions:''})
  const [creatingAgent, setCreatingAgent] = useState(false)
  const [createStatus, setCreateStatus] = useState('')
  const [agent, edit] = useState<Agent>()
  const [selectedAgent, selectAgent] = useState('')
  const [setup, setSetup] = useState('')
  const [testPrompt, setTestPrompt] = useState('')
  const [testResult, setTestResult] = useState('')
  const [task, setTask] = useState('Prepare a release note for the updated setup guide.')
  const [stages, setStages] = useState<Stage[]>([fresh()])
  const [title, name] = useState('My first workflow')
  const [shared, setShared] = useState<SharedWorkflow[]>([])
  const [opened, setOpened] = useState({name:"",revision:0})
  const [saved, library] = useState<string[]>([])
  const [status, report] = useState('')
  const [trace, log] = useState<Exchange[]>([])
  const replies = trace.filter(event => event.kind === 'reply' && event.sender?.startsWith('Step '))
  const [busy, lock] = useState(false)
  const [running, setRunning] = useState(false)
  const exchanges = new Map(trace.filter(event => event.requestId && event.sender).map(event => [event.requestId, event]))
  function openShared(workflow: SharedWorkflow) {
    setOpened(workflow)
    name(workflow.name)
    setTask(workflow.task)
    setStages(workflow.stages)
    log([])
    report('')
  }
  useEffect(() => { request(endpoint).then(listAgents).catch(e => report(e.message))
    request('/api/workflows/team/library').then((workflows: SharedWorkflow[]) => {
      setShared(workflows)
      const linkedName = new URLSearchParams(location.search).get('workflow')
      if (!linkedName) return
      const linked = workflows.find(workflow => workflow.name === linkedName)
      if (linked) openShared(linked)
      else report('This workflow could not be found on this host.')
    }).catch(e=>report(e.message))
    library(Object.keys(localStorage).filter(k=>k.startsWith('nodal.recipe.')).map(k=>k.slice(13)))
  }, [])
  async function guard(action:()=>Promise<void>) {
    lock(true); report('')
    try { await action() } catch(e) { report(e instanceof Error ? e.message : 'Operation failed') } finally {lock(false)}
  }
  async function save(key:'instructions'|'settings') {
    if (!agent) return
    const result:Agent = await request(endpoint+'/'+agent.name,{method:'PUT',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({revision:agent.revision,[key]:agent[key]})})
    setSetup(''); setTestResult(''); edit({...agent,revision:result.revision}); report('Saved to the agent.')
  }
  function update(i:number,patch:Partial<Stage>) {setStages(stages.map((s,j)=>i===j?{...s,...patch}:s))}
  function moveStep(index: number, direction: -1 | 1) {
    const destination = index + direction
    setStages(current => {
      const reordered = [...current]
      const step = reordered[index]
      reordered[index] = reordered[destination]
      reordered[destination] = step
      return reordered
    })
    report(`Moved step ${index + 1} to position ${destination + 1}.`)
  }

  function duplicateStep(index: number) {
    setStages(current => [...current.slice(0, index + 1), {...current[index]}, ...current.slice(index + 1)])
    report(`Duplicated step ${index + 1}.`)
  }
  const missingAgents = [...new Set(stages.flatMap(stage => [...stage.agents, stage.contains && stage.otherwise].filter(Boolean)))].filter(id => !list.available.includes(id!))
  const canRun = task.trim() && list.available.length > 0 && missingAgents.length === 0 &&
    stages.every(stage => stage.agents.length >= 1 && stage.agents.length <= 3)
  async function run() {
    log([]); setRunning(true)
    try {
      const result = await execute(task, stages, event => log(old => [...old, event]))
      report(result)
    } finally { setRunning(false) }
  }
  return <div className="app"><Topbar active="team"/><main id="workspace-main" className="workflow-page team"><h1>Team workspace</h1>
    <p>Choose who will do the work, describe the task, then run it. Try Publisher first with sample data.</p>
    <fieldset disabled={busy}><legend>Build a workflow</legend>
    <div className="workflow-actions">{starters.map(t=><button className="secondary" key={t.name} onClick={()=>{setOpened({name:'',revision:0});name(t.name);setTask(t.task);setStages(t.stages);log([]);report('')}}>{t.name}</button>)}</div>
    <label>Open team workflow<select value="" onChange={e=>{const v=shared.find(x=>x.name===e.target.value);if(v) openShared(v)}}><option value="">Choose from the shared library</option>{shared.map(v=><option key={v.name}>{v.name}</option>)}</select></label>
    <label>Open saved workflow<select value="" onChange={e=>{setOpened({name:'',revision:0});const k=e.target.value;const v=JSON.parse(localStorage.getItem('nodal.recipe.'+k)!);name(k);setTask(v.task);setStages(v.stages);log([]);report('')}}><option value="">Choose from this browser</option>{saved.map(k=><option key={k}>{k}</option>)}</select></label>
    <label>Import workflow file<input type="file" accept=".json,application/json" onChange={event => {
      const file = event.currentTarget.files?.[0]
      event.currentTarget.value = ''
      if (file) void guard(async () => {
        const draft = await readWorkflowFile(file)
        openShared({...draft, revision:0})
        report('Workflow loaded. Review the steps before running or saving.')
      })
    }}/></label>
    <label>Workflow name<input maxLength={100} value={title} onChange={e=>name(e.target.value)}/></label>
    <label>What needs to get done?<textarea maxLength={8000} value={task} onChange={e=>setTask(e.target.value)}/></label>
    {stages.map((s,i)=><fieldset key={i}><legend>Step {i+1}</legend><p>Selected agents work together in parallel. Their replies become the next step’s input.</p>
    <div className="choices">{list.available.map(a=><label key={a}><input type="checkbox" checked={s.agents.includes(a)} onChange={e=>update(i,{agents:e.target.checked?[...s.agents,a]:s.agents.filter(x=>x!==a)})}/>{a}</label>)}</div>
    {s.agents.filter(id => list.available.length > 0 && !list.available.includes(id)).map(id =>
      <button className="secondary" key={id} onClick={() => update(i, {agents:s.agents.filter(agentId => agentId !== id)})}>Remove unavailable agent {id}</button>)}
    <label>Instructions for this step<input maxLength={1500} value={s.instruction} onChange={e=>update(i,{instruction:e.target.value})}/></label>
    <label>Only run when the input contains<input maxLength={160} placeholder="Leave blank to always run" value={s.contains} onChange={e=>update(i,{contains:e.target.value})}/></label>
    {s.contains && <label>If the phrase is missing<select value={s.otherwise || ''} onChange={e=>update(i,{otherwise:e.target.value})}><option value="">Skip this step</option>{s.otherwise && !list.available.includes(s.otherwise) && <option value={s.otherwise}>{s.otherwise} (unavailable)</option>}{list.available.map(a=><option key={a} value={a}>Ask {a}</option>)}</select></label>}
    <div className="workflow-actions">
      <button className="secondary" disabled={i === 0} onClick={() => moveStep(i, -1)}>Move earlier</button>
      <button className="secondary" disabled={i === stages.length - 1} onClick={() => moveStep(i, 1)}>Move later</button>
      <button className="secondary" disabled={stages.length >= 8} onClick={() => duplicateStep(i)}>Duplicate step</button>
      <button className="secondary" disabled={stages.length === 1} onClick={() => {
        setStages(stages.filter((_, index) => i !== index))
        report(`Removed step ${i + 1}.`)
      }}>Remove step</button>
    </div></fieldset>)}
    {list.available.length > 0 && missingAgents.length > 0 && <p role="alert">Replace unavailable agents: {missingAgents.join(', ')}.</p>}
    <div className="workflow-actions"><button className="secondary" disabled={stages.length>=8} onClick={()=>setStages([...stages,fresh()])}>Add step</button>
    <button className="secondary" disabled={!title.trim()} onClick={()=>guard(async()=>{localStorage.setItem('nodal.recipe.'+title,JSON.stringify({task,stages}));library([...new Set([...saved,title])]);report('Workflow saved in this browser.')})}>Save workflow</button>
    <button className="secondary" disabled={!title.trim()} onClick={()=>guard(async()=>{
      const v=await request('/api/workflows/team/library',{method:'PUT',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name:title,revision:title===opened.name?opened.revision:0,task,stages})})
      setOpened(v);setShared(await request('/api/workflows/team/library'));report('Saved to the team library.')
    })}>Save to team library</button>
    <button className="secondary" disabled={!title.trim() || !task.trim() || stages.some(stage => !stage.agents.length || stage.agents.length > 3)}
      onClick={() => downloadWorkflow({name:title, task, stages})}>Download workflow file</button>
    <button className="primary" disabled={!canRun} onClick={()=>guard(run)}>Run workflow</button></div></fieldset>
    {opened.name === title && opened.revision > 0 && <a className="team-link" href={`?workflow=${encodeURIComponent(opened.name)}`}>Link to saved workflow</a>}
    <p role="status">{busy?'Working…':status}</p>{exchanges.size > 0 && <section aria-label="Run progress">
      <h2>Run progress</h2>
      <ul>{Array.from(exchanges.values(), exchange => <li key={exchange.requestId}>
        <strong>{exchange.sender} · {exchange.target}</strong>
        <span>{exchange.kind === 'reply' ? 'Replied' : exchange.kind === 'exchange_error' ? exchange.text : running ? 'Waiting for reply' : 'No reply'}</span>
      </li>)}</ul>
    </section>}{replies.length>0 && <section aria-label="Agent replies"><h2>Agent replies</h2><div className="reply-grid">{replies.map((r,i)=><article key={i}><small>{r.sender}</small><h3>{r.target}</h3><p>{r.text}</p></article>)}</div></section>}{trace.length>0 && <details><summary>View run history for this task</summary>{trace.map((t,i)=><p key={i}>+{t.ms} ms · {t.kind} · {t.target} {t.text}</p>)}</details>}
    <fieldset disabled={busy}><legend>Manage connected agents</legend>
    <details onToggle={event => setCreatingAgent(event.currentTarget.open)}>
      <summary>Add a local Ollama agent</summary>
      <label>New agent name<input placeholder="release-writer" maxLength={48} pattern="[a-z0-9-]+" value={newAgent.name} onChange={e=>setNewAgent({...newAgent,name:e.target.value})}/></label>
      {creatingAgent && <ModelCatalog disabled={busy} onChoose={model => setNewAgent(current => ({...current, model}))}/>}
      <label>Ollama model tag<input placeholder="llama3.2" maxLength={128} value={newAgent.model} onChange={e=>setNewAgent({...newAgent,model:e.target.value})}/></label>
      <label>Starting instructions<textarea maxLength={32000} value={newAgent.instructions} onChange={e=>setNewAgent({...newAgent,instructions:e.target.value})}/></label>
      <button className="secondary" disabled={!newAgent.name.trim() || !newAgent.model.trim()} onClick={()=>guard(async()=>{
        setCreateStatus('')
        try {
          const created: Agent = await request(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({...newAgent,name:newAgent.name.trim(),model:newAgent.model.trim()})})
          listAgents(current => ({
            agents:[...new Set([...current.agents,created.name])],
            available:[...new Set([...current.available,created.name])],
          }))
          selectAgent(created.name)
          edit(created)
          setSetup('')
          setTestResult('')
          setNewAgent({name:'',model:'',instructions:''})
          setCreateStatus('Agent created. It is available in your workflows.')
        } catch (error) {
          setCreateStatus(error instanceof Error ? error.message : 'Could not create the agent.')
        }
      })}>Create local agent</button>
      <p role="status">{createStatus}</p>
    </details>
    <label>Agent<select value={selectedAgent} onChange={e=>{const id=e.target.value;selectAgent(id);edit(undefined);setSetup('');setTestResult('');void guard(async()=>edit(await request(endpoint+'/'+id)))}}><option value="" disabled>Select an agent</option>{list.agents.map(a=><option key={a}>{a}</option>)}</select></label>
    {!list.agents.length && <p>Your administrator can connect a local agent using the Team workspace guide in the README.</p>}
    {selectedAgent && <><button className="secondary" onClick={()=>guard(async()=>{
      setSetup('')
      try {
        const check: {issues:string[]; adapter:string} = await request(endpoint+'/'+selectedAgent+'/readiness')
        setSetup(check.issues.join(' ') || (check.adapter==='ollama'
          ? 'Instruction files and the local model are available. Run a task to check replies and tools.'
          : 'Instruction files and the CLI are available. Run a task to check provider access and replies.'))
      } catch (error) {
        setSetup(error instanceof Error ? error.message : 'Setup check failed.')
      }
    })}>Check saved setup</button>
    <p aria-live="polite">{setup}</p></>}
    {agent && <><label>Agent instructions<textarea rows={6} value={agent.instructions} onChange={e=>edit({...agent,instructions:e.target.value})}/></label>
    <button className="secondary" onClick={()=>guard(()=>save('instructions'))}>Save instruction file</button>
    <label>Language model<input value={agent.settings.model} onChange={e=>edit({...agent,settings:{...agent.settings,model:e.target.value}})}/></label>
    {(['skills','tools','mcp'] as const).map(k=><fieldset key={k}><legend>{{skills:'Skills',tools:'Tools',mcp:'MCP connections'}[k]}</legend>
    {!agent.options[k].length && <small>No options registered.</small>}{agent.options[k].map(v=><label key={v}><input type="checkbox" checked={agent.settings[k].includes(v)} onChange={e=>edit({...agent,settings:{...agent.settings,[k]:e.target.checked?[...agent.settings[k],v]:agent.settings[k].filter(x=>x!==v)}})}/>{v}</label>)}</fieldset>)}
    <button className="secondary" onClick={()=>guard(()=>save('settings'))}>Apply model and resources</button>
    <fieldset>
      <legend>Test this agent</legend>
      <p>Send one prompt using the settings saved on the host.</p>
      <label>Test prompt<textarea maxLength={8000} value={testPrompt} onChange={e=>setTestPrompt(e.target.value)}/></label>
      <button className="secondary" disabled={!testPrompt.trim()} onClick={()=>guard(async()=>{
        setTestResult('Waiting for the agent…')
        try {
          setTestResult(await execute(testPrompt, [{...fresh(), agents:[agent.name]}], () => {}))
        } catch (error) {
          setTestResult(error instanceof Error ? error.message : 'Agent test failed.')
        }
      })}>Send test prompt</button>
      <p className="test-result" role="status">{testResult}</p>
    </fieldset></>}</fieldset>
  </main></div>
}
createRoot(document.getElementById('root')!).render(<Team/>)
