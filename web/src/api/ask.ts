import type { CustomerOption, LiveAnswer } from '../types'
import { ApiError, getJson, postJson, readAnswer } from './client'

// Ask the real system one question. The back end decides whose data may be used:
// a customer always asks as themselves; the developer passes the customer to ask as.
export function askQuestion(token: string, question: string, customerId?: number): Promise<LiveAnswer> {
  return postJson<LiveAnswer>('/api/ask', { question, customerId }, token)
}

// One Server-Sent Event: "event: <name>" and "data: <json>" lines.
function parseEvent(block: string): { name: string; data: unknown } {
  let name = 'message'
  let data = ''
  for (const line of block.split('\n')) {
    if (line.startsWith('event: ')) name = line.slice(7)
    else if (line.startsWith('data: ')) data += line.slice(6)
  }
  return { name, data: data ? JSON.parse(data) : null }
}

// The same question, but the answer arrives while the model writes it
// (POST /api/ask/stream, Server-Sent Events). onText gets the answer so far
// after every new piece; the promise ends with the complete answer.
// EventSource (the browser's built-in SSE client) cannot send a POST body or an
// Authorization header, so the stream is read with fetch instead.
export async function askQuestionStream(
  token: string,
  question: string,
  customerId: number | undefined,
  onText: (soFar: string) => void,
): Promise<LiveAnswer> {
  const response = await fetch('/api/ask/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ question, customerId }),
  })
  // 401 / 400 / 422 come back before the stream starts, as ordinary errors.
  if (!response.ok || !response.body) return readAnswer<LiveAnswer>(response)

  const reader = response.body.getReader()
  const decoder = new TextDecoder() // stream: true keeps a character split across two pieces intact
  let buffer = ''
  let text = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    // Events end with a blank line; a piece may hold several events, or half of one.
    let end = buffer.indexOf('\n\n')
    while (end !== -1) {
      const event = parseEvent(buffer.slice(0, end))
      buffer = buffer.slice(end + 2)
      if (event.name === 'token') {
        text += (event.data as { text: string }).text
        onText(text)
      } else if (event.name === 'done') {
        return event.data as LiveAnswer
      } else if (event.name === 'error') {
        const { status, detail } = event.data as { status: number; detail: string }
        throw new ApiError(status, detail)
      }
      end = buffer.indexOf('\n\n')
    }
  }
  throw new ApiError(0, 'The answer stopped before it was finished. Please try again.')
}

// Developer only: the customers to choose from.
export function getCustomers(token: string): Promise<CustomerOption[]> {
  return getJson<CustomerOption[]>('/api/customers', token)
}
