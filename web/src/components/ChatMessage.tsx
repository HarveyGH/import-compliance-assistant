import Markdown from 'react-markdown'
import type { Message } from '../types'

// The props this component expects from its parent.
type ChatMessageProps = {
  role: Message['role']
  text: string
  failed?: boolean // a live request that went wrong: shown as an error
  streaming?: boolean // the answer is still being written: show a cursor after the text
}

// One chat bubble. The parent decides who is speaking and what is said.
// Answers may contain Markdown (**bold**, lists), so they are rendered with react-markdown.
function ChatMessage({ role, text, failed = false, streaming = false }: ChatMessageProps) {
  if (failed) return <div className="message assistant failed">Could not get an answer: {text}</div>
  return (
    <div className={`message ${role}${streaming ? ' streaming' : ''}`}>
      {role === 'assistant' ? <Markdown>{text}</Markdown> : text}
    </div>
  )
}

export default ChatMessage
