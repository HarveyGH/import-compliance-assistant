import type { Message } from '../types'

// One question the user asked in live mode, and where its answer stands.
export type AskedQuestion = {
  id: number // the question message's id (its element is "message-<id>")
  text: string
  status: 'waiting' | 'answered' | 'failed'
}

type AskedListProps = {
  questions: AskedQuestion[]
  onJump: (id: number) => void
}

// Turn the conversation into the "Your questions" list: every question asked
// live, with the state of the answer that follows it.
export function askedQuestions(messages: Message[]): AskedQuestion[] {
  return messages.flatMap((m, i) => {
    if (m.role !== 'user' || !m.asked) return []
    const answer = messages[i + 1] // a question and its answer are always added together
    const status = answer?.pending ? 'waiting' : answer?.failed ? 'failed' : 'answered'
    return [{ id: m.id, text: m.text, status }]
  })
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
