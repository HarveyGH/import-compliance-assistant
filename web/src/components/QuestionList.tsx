import type { EvalCase } from '../types'

type QuestionListProps = {
  cases: EvalCase[]
  selectedId: string
  onSelect: (item: EvalCase) => void
}

// The sidebar list. It owns no state: the parent tells it which question
// is selected, and it tells the parent when a question is clicked.
function QuestionList({ cases, selectedId, onSelect }: QuestionListProps) {
  return (
    <ul className="question-list">
      {cases.map((item) => (
        <li
          key={item.id}
          className={item.id === selectedId ? 'question-item selected' : 'question-item'}
          onClick={() => onSelect(item)}
        >
          {item.question}
        </li>
      ))}
    </ul>
  )
}

export default QuestionList