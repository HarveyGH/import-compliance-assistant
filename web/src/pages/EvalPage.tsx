import { Link, useSearchParams } from 'react-router'
import StatTile from '../components/StatTile'
import TypeScoreChart from '../components/TypeScoreChart'
import { TYPE_LABELS, TYPE_ORDER } from '../eval/labels'
import { correctnessOf, percent, summarize } from '../eval/summarize'
import { useEvalData } from '../hooks/useEvalData'
import type { QuestionType } from '../types'

// The evaluation dashboard: headline numbers, scores by question type,
// and a table of every question that can be filtered.
function EvalPage() {
  const { data, error, loading } = useEvalData('eval')

  // The filters live in the address (?type=multi_hop&missed=1),
  // so a refresh or a shared link keeps them.
  const [searchParams, setSearchParams] = useSearchParams()
  const typeFilter = (searchParams.get('type') ?? 'all') as QuestionType | 'all'
  const onlyMissed = searchParams.get('missed') === '1'

  // Change one filter in the address. A null value removes it.
  function setFilter(key: string, value: string | null) {
    const next = new URLSearchParams(searchParams)
    if (value === null) next.delete(key)
    else next.set(key, value)
    setSearchParams(next, { replace: true })
  }

  if (loading) return <main className="page"><p className="status">Loading...</p></main>
  if (error || !data) {
    return (
      <main className="page">
        <p className="status error">Could not load eval.json ({error}).</p>
      </main>
    )
  }

  const summary = summarize(data.cases)

  // The rows of the table, after both filters.
  const rows = data.cases.filter(
    (item) =>
      (typeFilter === 'all' || item.type === typeFilter) &&
      (!onlyMissed || correctnessOf(item) < 1),
  )

  return (
    <main className="page">
      <h1>Evaluation</h1>
      <p className="subtitle">
        {summary.total} questions, judged by {data.judge}.
      </p>

      {/* Headline numbers */}
      <div className="stat-row">
        <StatTile
          label="Correctness"
          value={percent(summary.correctness)}
          note={`${summary.fullMarks} of ${summary.total} got full marks`}
        />
        <StatTile
          label="Faithfulness"
          value={summary.faithfulness === null ? '-' : summary.faithfulness.toFixed(2)}
          note={`Answers backed by retrieved text (${summary.faithfulnessCount} scored)`}
        />
        <StatTile
          label="Refused by code"
          value={String(summary.refusedByCode)}
          note="Asked for another customer's data"
        />
        <StatTile label="Questions" value={String(summary.total)} note="In this test set" />
      </div>

      <h2>Correctness by question type</h2>
      <TypeScoreChart
        rows={summary.byType}
        selected={typeFilter}
        onSelect={(type) => setFilter('type', type)}
      />

      <h2>All questions</h2>

      {/* Filters, in one row above the table */}
      <div className="filters">
        <label>
          Type{' '}
          <select
            value={typeFilter}
            onChange={(e) => setFilter('type', e.target.value === 'all' ? null : e.target.value)}
          >
            <option value="all">All types</option>
            {TYPE_ORDER.map((type) => (
              <option key={type} value={type}>
                {TYPE_LABELS[type]}
              </option>
            ))}
          </select>
        </label>

        <label>
          <input
            type="checkbox"
            checked={onlyMissed}
            onChange={(e) => setFilter('missed', e.target.checked ? '1' : null)}
          />{' '}
          Only questions below full marks
        </label>

        <span className="filter-count">
          Showing {rows.length} of {summary.total}
        </span>
      </div>

      {rows.length === 0 ? (
        <p className="empty-hint">No questions match these filters.</p>
      ) : (
        /* The wrapper lets the table scroll sideways on a narrow screen */
        <div className="table-scroll">
          <table className="eval-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Type</th>
                <th>Question</th>
                <th>Correctness</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Link to={`/eval/${item.id}`}>{item.id}</Link>
                  </td>
                  <td>{TYPE_LABELS[item.type]}</td>
                  <td>{item.question}</td>
                  <td className={correctnessOf(item) < 1 ? 'score-missed' : ''}>
                    {item.correctness?.score ?? '-'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  )
}

export default EvalPage
