import { TYPE_LABELS } from '../eval/labels'
import { percent, type TypeSummary } from '../eval/summarize'
import type { QuestionType } from '../types'

type TypeScoreChartProps = {
  rows: TypeSummary[]
  selected: QuestionType | 'all'
  onSelect: (type: QuestionType) => void
}

// One row per question type: name, a bar as long as its average score, the number.
// Drawn with plain HTML and CSS: the bar is a box whose width is the score in percent.
// Clicking a row filters the table below to that type.
function TypeScoreChart({ rows, selected, onSelect }: TypeScoreChartProps) {
  return (
    <div className="type-chart">
      {rows.map((row) => (
        <button
          key={row.type}
          className={row.type === selected ? 'type-row selected' : 'type-row'}
          onClick={() => onSelect(row.type)}
          title={`${TYPE_LABELS[row.type]}: average correctness ${percent(row.correctness)} over ${row.count} questions. Click to filter the table.`}
        >
          <span className="type-name">{TYPE_LABELS[row.type]}</span>
          <span className="type-track">
            <span className="type-bar" style={{ width: percent(row.correctness) }} />
          </span>
          <span className="type-value">
            {percent(row.correctness)} <span className="type-count">({row.count})</span>
          </span>
        </button>
      ))}
    </div>
  )
}

export default TypeScoreChart
