import { useState } from 'react'
import type { LiveAnswer, LiveTrace } from '../types'

// Tool results arrive as text that is often JSON. Show JSON indented, anything else as is.
function pretty(value: unknown): string {
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2)
    } catch {
      return value
    }
  }
  return JSON.stringify(value, null, 2)
}

// How the system handled the question, in a few words.
function describeRoute(trace: LiveTrace): string {
  if (trace.refused) return 'Refused by code before calling the model'
  if (trace.react_error) return 'ReAct agent (failed)'
  if (trace.react) return 'ReAct agent (several reasoning steps)'
  if (trace.tool_calls.length === 0) return 'Answered without calling a tool'
  return `Fast path: ${trace.route?.tool ?? 'follow-up'}`
}

type LiveTracePanelProps = {
  live: LiveAnswer
}

// The execution trace of a live answer (developer only). Like TracePanel, but built
// from what the back end recorded for this very question, tool results included.
function LiveTracePanel({ live }: LiveTracePanelProps) {
  const [open, setOpen] = useState(false)
  const trace = live.trace
  if (!trace) return null

  // "Assistant (LLM error: ...)" tells the developer the model failed on this turn.
  const problem = live.label && live.label !== 'Assistant' ? live.label : null

  return (
    <div className="trace">
      <button className="trace-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? '▾' : '▸'} Execution trace (live{live.seconds !== null && `, ${live.seconds}s`})
      </button>

      {open && (
        <div className="trace-body">
          <dl className="trace-facts">
            <dt>Asked as</dt>
            <dd>Customer {live.askedAs}</dd>

            <dt>Route</dt>
            <dd>{describeRoute(trace)}</dd>

            {trace.question_routed && trace.question_routed !== trace.question && (
              <>
                <dt>Rewritten to</dt>
                <dd>{trace.question_routed}</dd>
              </>
            )}

            {trace.refused && (
              <>
                <dt>Refused because</dt>
                <dd>Asked about {trace.refused}</dd>
              </>
            )}

            {problem && (
              <>
                <dt>Problem</dt>
                <dd className="trace-problem">{problem}</dd>
              </>
            )}
          </dl>

          <h4>Tool calls ({trace.tool_calls.length})</h4>
          {trace.tool_calls.length === 0 && <p className="trace-empty">No tool was called.</p>}

          {trace.tool_calls.map((call, i) => (
            <details key={i} className="trace-piece">
              <summary>
                {i + 1}. <span className="tag">{call.name}</span>
                {call.error && <span className="trace-problem"> failed</span>}
              </summary>
              <pre>{`args: ${pretty(call.args)}\n\n${call.error ? `error: ${call.error}` : pretty(call.result)}`}</pre>
            </details>
          ))}

          {trace.react && (
            <details className="trace-piece">
              <summary>ReAct steps ({trace.react.length})</summary>
              <pre>{pretty(trace.react)}</pre>
            </details>
          )}
        </div>
      )}
    </div>
  )
}

export default LiveTracePanel
