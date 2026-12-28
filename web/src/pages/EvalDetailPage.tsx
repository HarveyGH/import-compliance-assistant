import Markdown from 'react-markdown'
import { Link, useParams } from 'react-router'
import TracePanel from '../components/TracePanel'
import { TYPE_LABELS } from '../eval/labels'
import { useEvalData } from '../hooks/useEvalData'

// The detail page of one question. The address /eval/a001 shows question a001.
function EvalDetailPage() {
  // useParams reads the ":id" part of the address.
  const { id } = useParams()
  const { data, error, loading } = useEvalData('eval')

  // Find the question whose id matches the address.
  const item = data?.cases.find((c) => c.id === id)

  return (
    <main className="page">
      <Link to="/eval">&larr; Back to all questions</Link>

      {loading && <p className="status">Loading...</p>}
      {error && <p className="status error">Could not load eval.json ({error}).</p>}
      {data && !item && <p className="status error">No question with id "{id}".</p>}

      {item && (
        <>
          <h1>Question {item.id}</h1>
          <p className="subtitle">Type: {TYPE_LABELS[item.type]}</p>

          <h2>Question</h2>
          <div className="detail-box">{item.question}</div>

          <h2>Answer from the system</h2>
          <div className="detail-box markdown">
            <Markdown>{item.answer}</Markdown>
          </div>

          <h2>How the answer was produced</h2>
          <TracePanel item={item} defaultOpen />

          <h2>Expected answer</h2>
          <div className="detail-box">{item.expected}</div>

          <h2>Judge: correctness {item.correctness?.score ?? '-'}</h2>
          <div className="detail-box">{item.correctness?.reason ?? 'No reason recorded.'}</div>
        </>
      )}
    </main>
  )
}

export default EvalDetailPage