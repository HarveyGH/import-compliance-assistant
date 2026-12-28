import { useState, type FormEvent } from 'react'

type AskBoxProps = {
  busy: boolean // waiting for an answer: no new question until it arrives
  draft: string // text put in from outside (clicking a question on the left)
  onAsk: (question: string) => void
}

// The question input for live mode.
function AskBox({ busy, draft, onAsk }: AskBoxProps) {
  const [text, setText] = useState(draft)
  const [lastDraft, setLastDraft] = useState(draft)

  // A new draft from the parent replaces what is typed. (Adjusting state while
  // rendering, the pattern React recommends instead of an effect for this.)
  if (draft !== lastDraft) {
    setLastDraft(draft)
    setText(draft)
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault() // a form would otherwise reload the page
    const question = text.trim()
    if (!question || busy) return
    onAsk(question)
    setText('')
  }

  return (
    <form className="ask-box" onSubmit={handleSubmit}>
      <input
        aria-label="Your question"
        placeholder="Ask about your orders, tariffs or import rules..."
        value={text}
        maxLength={1000}
        onChange={(event) => setText(event.target.value)}
      />
      <button type="submit" disabled={busy || text.trim() === ''}>
        {busy ? 'Waiting...' : 'Send'}
      </button>
    </form>
  )
}

export default AskBox
