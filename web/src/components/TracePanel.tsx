import { useState } from 'react'
import type { EvalCase } from '../types'

// A retrieved piece is either "[file.md] text" from the documents,
// or a JSON record from the knowledge graph. Split off where it came from.
function splitSource(piece: string): { source: string; text: string } {
  const match = piece.match(/^\[([^\]]+)\]\s*/)
  if (match) return { source: match[1], text: piece.slice(match[0].length) }
  if (piece.startsWith('{')) return { source: 'Knowledge graph record', text: piece }
  return { source: 'Text', text: piece }
}

// How the system handled the question, in a few words.
function describeRoute(item: EvalCase): string {
  if (item.refusedByCode) return 'Refused by code before calling the model'
  if (item.usedReact) return 'ReAct agent (several reasoning steps)'
  if (item.toolsCalled.length === 0) return 'Answered without calling a tool'
  return 'Fast path (one tool call)'
}

type TracePanelProps = {
  item: EvalCase
  defaultOpen?: boolean // start expanded? (default: no)
}

// "How did the system get this answer?" Used under chat answers
// (developer only) and on the question detail page.
function TracePanel({ item, defaultOpen = false }: TracePanelProps) {
  const [open, setOpen] = useState(defaultOpen)

  return (
    <div className="trace">
      <button className="trace-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? '▾' : '▸'} Execution trace
      </button>

      {open && (
        <div className="trace-body">
          <dl className="trace-facts">
            <dt>Route</dt>
            <dd>{describeRoute(item)}</dd>

            {item.refusedByCode && (
              <>
                <dt>Refused because</dt>
                <dd>Asked about {item.refusedByCode}</dd>
              </>
            )}

            <dt>Tools called</dt>
            <dd>
              {item.toolsCalled.length === 0
                ? 'None'
                : item.toolsCalled.map((tool, i) => (
                    <span key={i} className="tag">
                      {tool}
                    </span>
                  ))}
            </dd>

            <dt>Evidence found</dt>
            <dd>
              {item.evidence.total === 0
                ? 'No evidence quotes for this question'
                : `${item.evidence.found} of ${item.evidence.total}`}
            </dd>
          </dl>

          <h4>Retrieved pieces ({item.retrieved.length})</h4>
          {item.retrieved.length === 0 && <p className="trace-empty">Nothing was retrieved.</p>}

          {/* <details> is built into HTML: it opens and closes by itself, no state needed */}
          {item.retrieved.map((piece, i) => {
            const { source, text } = splitSource(piece)
            return (
              <details key={i} className="trace-piece">
                <summary>
                  {i + 1}. {source}
                </summary>
                <pre>{text}</pre>
              </details>
            )
          })}
        </div>
      )}
    </div>
  )
}

export default TracePanel
