import { useStore } from 'zustand'
import { useEffect, useRef } from 'react'
import { Activity, ChevronDown, ChevronRight, Radio } from 'lucide-react'
import { demoQuestion, simulation } from './simulation'

export function ActivityPanel({ open, toggle }: { open: boolean; toggle: () => void }) {
  const events = useStore(simulation, (state) => state.events)
  const running = useStore(simulation, (state) => state.running)
  const phase = useStore(simulation, (state) => state.phase)
  const summary = useStore(simulation, (state) => state.summary)
  const log = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [events, open])
  return (
    <section className="activity" data-open={open ? 'true' : 'false'} aria-label="Simulation activity">
      <div className="activity-header">
        <button className="activity-toggle" aria-expanded={open} aria-controls="simulation-timeline" onClick={toggle}>
          {open ? <ChevronDown size={15} aria-hidden="true" /> : <ChevronRight size={15} aria-hidden="true" />}
          <Activity size={16} aria-hidden="true" /> Run evidence <span className="event-count">{events.length}</span>
        </button>
        {open && events.length > 0 && <button disabled={running} onClick={simulation.getState().clear}>Clear</button>}
      </div>
      <div id="simulation-timeline" className="activity-body" hidden={!open}>
        <div className="run-summary" role="status" data-complete={Boolean(summary?.takeaway)}>
          <span>{running ? 'Simulation running' : summary ? 'Simulation complete' : 'Driver request'}</span>
          <strong>{summary?.takeaway || phase || demoQuestion}</strong>
          {summary?.evidence && <p>{summary.evidence}</p>}
          <small>{summary ? `${summary.agent} · ${summary.received} of ${summary.delegated} ${summary.delegated === 1 ? 'reply' : 'replies'} received` : 'Sample telemetry and fuel data'}</small>
        </div>
        <div ref={log} className="activity-content" role="log" aria-label="Simulation events">
          {events.length === 0 ? (
            <div className="activity-empty">
              <Radio size={19} aria-hidden="true" />
              <div><strong>Ready to run</strong><small>Task sends, reviews, and replies will appear here.</small></div>
            </div>
          ) : events.map((event, index) => {
            const seconds = (event.elapsedMs / 1000).toFixed(2)
            return (
              <div className="event" key={index}>
                <time dateTime={`PT${seconds}S`}>+{seconds}s</time>
                <span className={`event-kind ${event.kind}`}>{event.kind}</span>
                <span>{event.message}</span>
              </div>
            )
          })}
        </div>
      </div>
    </section>
  )
}
