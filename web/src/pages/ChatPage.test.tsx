import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthContext } from '../auth/useAuth'
import { fakeCase } from '../test/fakeCases'
import type { EvalData, User } from '../types'
import ChatPage from './ChatPage'

// Made-up data that the page "downloads" instead of the real eval.json.
const fakeData: EvalData = {
  judge: 'test-judge',
  public: false,
  cases: [fakeCase({ id: 'a001', question: 'What is BMS?', answer: 'Battery Management System' })],
}

// Draw the chat page as if this user were logged in.
function renderAs(user: User, token: string | null = null) {
  render(
    <AuthContext.Provider value={{ user, token, login: () => {}, logout: () => {} }}>
      <ChatPage />
    </AuthContext.Provider>,
  )
}

describe('ChatPage', () => {
  // Replace fetch with a fake that returns fakeData, and put the real one back afterwards.
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(fakeData))),
    )
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('shows the developer an execution trace under the answer', async () => {
    renderAs({ role: 'developer' })

    // findBy... waits for the question to appear (the data loads asynchronously).
    await userEvent.click(await screen.findByText('What is BMS?'))

    expect(screen.getByText('Battery Management System')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /execution trace/i })).toBeInTheDocument()
  })

  it('does not show a customer the execution trace', async () => {
    renderAs({ role: 'customer', customerId: 22 })

    await userEvent.click(await screen.findByText('What is BMS?'))

    // The answer is there...
    expect(screen.getByText('Battery Management System')).toBeInTheDocument()
    // ...but the trace panel is not. (queryBy... returns null instead of failing.)
    expect(screen.queryByRole('button', { name: /execution trace/i })).not.toBeInTheDocument()
  })

  it('asks the back end, with the token, when logged in through it', async () => {
    renderAs({ role: 'customer', customerId: 22 }, 'fake-token')

    await screen.findByText('What is BMS?')

    // The page loaded /api/cases and sent the token, instead of reading the public file.
    const [url, options] = vi.mocked(fetch).mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/cases')
    expect(options.headers).toEqual({ Authorization: 'Bearer fake-token' })
  })
})
