import { useEffect, useRef, useState } from 'react'
import { askQuestionStream } from '../api/ask'
import { ApiError } from '../api/client'
import { describeUser } from '../auth/describeUser'
import { useAuth } from '../auth/useAuth'
import { visibleCases } from '../auth/visibleCases'
import AskBox from '../components/AskBox'
import AskedList from '../components/AskedList'
import { askedQuestions } from '../components/askedQuestions'
import ChatMessage from '../components/ChatMessage'
import LiveTracePanel from '../components/LiveTracePanel'
import QuestionList from '../components/QuestionList'
import TracePanel from '../components/TracePanel'
import { useApiStatus } from '../hooks/useApiStatus'
import { useCustomers } from '../hooks/useCustomers'
import { useEvalData } from '../hooks/useEvalData'
import { byLanguage, type LangChoice } from '../eval/language'
import type { EvalCase, Message } from '../types'

// Replay: answers recorded during evaluation. Live: the real system answers now.
type Mode = 'replay' | 'live'

// The chat page. Replay mode: pick a question on the left, read the recorded answer.
// Live mode (logged in through the back end only): type any question and the real
// system answers it; clicking a question on the left puts it in the input box.
function ChatPage() {
  // The recorded questions and answers (from the back end, or the public file in demo mode).
  const { data, error, loading } = useEvalData()
  const { user, token, logout } = useAuth()
  const apiStatus = useApiStatus()

  // Only the questions this user may see. (RequireAuth makes sure user is set,
  // but TypeScript cannot know that, so we still check.)
  const cases = data && user ? visibleCases(data.cases, user) : []

  // The sidebar shows English questions first; Chinese ones are one click away.
  const [questionLang, setQuestionLang] = useState<LangChoice>('en')
  const listed = byLanguage(cases, questionLang)

  // Only the developer sees how each answer was produced.
  const isDeveloper = user?.role === 'developer'

  // Live mode needs a real login (a token) and a running back end.
  const canGoLive = token !== null && apiStatus === 'online'
  const [mode, setMode] = useState<Mode>('replay')
  const live = mode === 'live' && canGoLive

  // The developer has no customer id, so they pick a customer to ask as.
  const { customers, error: customersError } = useCustomers(live && isDeveloper)
  const [askAs, setAskAs] = useState<number | null>(null)
  const askAsId = askAs ?? customers[0]?.customerId ?? null

  const [messages, setMessages] = useState<Message[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [draft, setDraft] = useState('') // live mode: a picked question waiting in the box
  const [busy, setBusy] = useState(false) // live mode: waiting for an answer

  // Message ids: a counter that survives renders without causing them.
  const nextId = useRef(0)
  const bottomRef = useRef<HTMLDivElement>(null)

  // Every time the conversation changes, scroll the newest message into view.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  function newId() {
    nextId.current += 1
    return nextId.current
  }

  // Called by QuestionList when the user clicks a question.
  function handleSelect(item: EvalCase) {
    setSelectedId(item.id)
    if (live) {
      setDraft(item.question) // ask it live, after the user presses Send
      return
    }
    // Replay: show the recorded answer right away.
    setMessages((old) => [
      ...old,
      { id: newId(), role: 'user', text: item.question },
      { id: newId(), role: 'assistant', text: item.answer, caseId: item.id },
    ])
  }

  // Live mode: send the question, show "thinking", then the answer as it is written.
  async function handleAsk(question: string) {
    if (!token) return
    // Ids are taken before setMessages: an updater function may run twice
    // (React's StrictMode does that on purpose), and must not count twice.
    const questionId = newId()
    const answerId = newId()
    setMessages((old) => [
      ...old,
      { id: questionId, role: 'user', text: question, asked: true },
      { id: answerId, role: 'assistant', text: 'Thinking... (the local model can take up to a minute)', pending: true },
    ])
    setDraft('')
    setBusy(true)

    // Only this one message changes; every other message stays as it was.
    const update = (changes: Partial<Message>) =>
      setMessages((old) => old.map((m) => (m.id === answerId ? { ...m, ...changes } : m)))

    try {
      const result = await askQuestionStream(token, question, isDeveloper ? (askAsId ?? undefined) : undefined, (soFar) =>
        update({ text: soFar, pending: false, streaming: true }),
      )
      // The complete answer replaces the streamed words (the system may add text around them).
      update({ text: result.answer, live: result, pending: false, streaming: false })
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        logout() // the login expired: RequireAuth sends the user to the login page
        return
      }
      update({ text: err instanceof Error ? err.message : String(err), failed: true, pending: false, streaming: false })
    } finally {
      setBusy(false)
    }
  }

  // "Your questions": the questions asked live in this conversation.
  const asked = live ? askedQuestions(messages) : []
  const [jumpedId, setJumpedId] = useState<number | null>(null)

  // Scroll the chat to a question and flash it, so the eye finds it.
  function handleJump(id: number) {
    document.getElementById(`message-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    setJumpedId(id)
    window.setTimeout(() => setJumpedId((current) => (current === id ? null : current)), 1500)
  }

  // Clears the screen only. In live mode the system still remembers this
  // conversation (e.g. the last tariff) until the back end restarts.
  function handleClear() {
    setMessages([])
    setSelectedId('')
  }

  return (
    <div className="chat-page">
      {/* Left column: questions the user can pick */}
      <aside className="sidebar">
        {asked.length > 0 && (
          <>
            <h2>Your questions</h2>
            <AskedList questions={asked} onJump={handleJump} />
          </>
        )}

        <h2>{live ? 'Sample questions' : 'Questions'}</h2>
        {live && <p className="sidebar-hint">Click one to put it in the box.</p>}

        {data && (
          <div className="mode-switch lang-switch" role="group" aria-label="Question language">
            {(
              [
                ['en', 'English'],
                ['zh', '中文'],
                ['all', 'All'],
              ] as const
            ).map(([value, label]) => (
              <button key={value} className={questionLang === value ? 'active' : ''} onClick={() => setQuestionLang(value)}>
                {label}
              </button>
            ))}
          </div>
        )}

        {loading && <p className="status">Loading questions...</p>}

        {error && (
          <p className="status error">
            Could not load eval.json ({error}). Run the export script, then refresh.
          </p>
        )}

        {data && <QuestionList cases={listed} selectedId={selectedId} onSelect={handleSelect} />}
      </aside>

      {/* Right column: the conversation */}
      <main className="chat">
        <h1>Chat</h1>

        {canGoLive && (
          <div className="mode-switch" role="group" aria-label="Answer mode">
            <button className={mode === 'replay' ? 'active' : ''} onClick={() => setMode('replay')}>
              Replay
            </button>
            <button className={mode === 'live' ? 'active' : ''} onClick={() => setMode('live')}>
              Live
            </button>
          </div>
        )}

        <p className="subtitle">
          {live
            ? 'Live mode: the real system (local model + MCP tools) answers your question now.'
            : 'Demo mode: answers are replayed from recorded runs.'}
          {user && !live && ` ${cases.length} questions available to ${describeUser(user)}.`}
        </p>

        {live && isDeveloper && (
          <label className="ask-as">
            Ask as{' '}
            <select
              value={askAsId ?? ''}
              onChange={(event) => setAskAs(Number(event.target.value))}
              disabled={busy}
            >
              {customers.map((c) => (
                <option key={c.customerId} value={c.customerId}>
                  Customer {c.customerId}: {c.name}
                </option>
              ))}
            </select>
            {customersError && <span className="status error"> {customersError}</span>}
          </label>
        )}

        <button className="clear-button" onClick={handleClear}>
          Clear conversation
        </button>

        {messages.length === 0 && (
          <p className="empty-hint">
            {live ? 'Type a question below, or pick one on the left.' : 'Pick a question on the left to start.'}
          </p>
        )}

        {messages.map((message) => {
          // The recorded question this answer came from (replay answers only).
          const item = cases.find((c) => c.id === message.caseId)
          return (
            <div
              key={message.id}
              id={`message-${message.id}`}
              className={[message.pending && 'pending', message.id === jumpedId && 'jumped'].filter(Boolean).join(' ') || undefined}
            >
              <ChatMessage role={message.role} text={message.text} failed={message.failed} streaming={message.streaming} />
              {isDeveloper && item && <TracePanel item={item} />}
              {isDeveloper && message.live && <LiveTracePanel live={message.live} />}
            </div>
          )
        })}

        {/* Scroll target: always right after the last message */}
        <div ref={bottomRef} />

        {live && <AskBox busy={busy || (isDeveloper && askAsId === null)} draft={draft} onAsk={handleAsk} />}
      </main>
    </div>
  )
}

export default ChatPage
