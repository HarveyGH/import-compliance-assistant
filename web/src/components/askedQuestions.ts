import type { Message } from '../types'

// One question the user asked in live mode, and where its answer stands.
export type AskedQuestion = {
  id: number // the question message's id (its element is "message-<id>")
  text: string
  status: 'waiting' | 'answered' | 'failed'
}

// Turn the conversation into the "Your questions" list: every question asked
// live, with the state of the answer that follows it.
export function askedQuestions(messages: Message[]): AskedQuestion[] {
  return messages.flatMap((m, i) => {
    if (m.role !== 'user' || !m.asked) return []
    const answer = messages[i + 1] // a question and its answer are always added together
    const status = answer?.pending || answer?.streaming ? 'waiting' : answer?.failed ? 'failed' : 'answered'
    return [{ id: m.id, text: m.text, status }]
  })
}
