import type { AskedQuestion } from './askedQuestions'

type AskedListProps = {
  questions: AskedQuestion[]
  onJump: (id: number) => void
}

const LABEL = { waiting: 'answering...', failed: 'no answer', answered: '' }

// The sidebar's "Your questions": click one to scroll the chat to it.
function AskedList({ questions, onJump }: AskedListProps) {
  return (
    <ol className="asked-list">
      {questions.map((q) => (
        <li key={q.id}>
          <button className={`asked-item ${q.status}`} onClick={() => onJump(q.id)}>
            <span className="asked-text">{q.text}</span>
            {LABEL[q.status] && <span className="asked-status">{LABEL[q.status]}</span>}
          </button>
        </li>
      ))}
    </ol>
  )
}

export default AskedList
