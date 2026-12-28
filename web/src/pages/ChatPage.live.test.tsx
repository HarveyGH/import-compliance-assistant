import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthContext } from '../auth/useAuth'
import { fakeCase } from '../test/fakeCases'
import type { EvalData, LiveAnswer, User } from '../types'
import ChatPage from './ChatPage'

const fakeData: EvalData = {
  judge: 'test-judge',
  public: false,
  cases: [fakeCase({ id: 'a001', question: 'What is BMS?', answer: 'Battery Management System' })],
}

// What the back end answers to /api/ask for the developer (a customer gets the nulls).
const devAnswer: LiveAnswer = {
  answer: 'You have 1 order.',
  label: 'Assistant',
  askedAs: 22,
  seconds: 3.2,
  trace: {
    question: 'my orders',
    question_routed: 'my orders',
    route: { tool: 'get_customer_orders', args: {} },
    refused: null,
    tool_calls: [{ name: 'get_customer_orders', args: {}, result: '{"orders": [1]}' }],
    react: null,
  },
}
const customerAnswer: LiveAnswer = { answer: 'You have 1 order.', label: null, trace: null, askedAs: null, seconds: null }

// A pretend back end: answers by URL. askReply decides what /api/ask returns.
function fakeBackend(askReply: () => Response) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      if (url === '/api/health') return new Response(JSON.stringify({ status: 'ok' }))
      if (url === '/api/cases' || url === '/data/eval.json') return new Response(JSON.stringify(fakeData))
      if (url === '/api/customers')
        return new Response(JSON.stringify([{ customerId: 22, name: 'Ivy Lee' }, { customerId: 39, name: 'Bo Wu' }]))
      if (url === '/api/ask') return askReply()
      return new Response('not found', { status: 404 })
    }),
  )
}

const logout = vi.fn()

function renderAs(user: User, token: string | null) {
  render(
    <AuthContext.Provider value={{ user, token, login: () => {}, logout }}>
      <ChatPage />
    </AuthContext.Provider>,
  )
}

// The body the page sent to /api/ask.
function askBody(): { question: string; customerId?: number } {
  const call = vi.mocked(fetch).mock.calls.find(([url]) => url === '/api/ask') as [string, RequestInit]
  return JSON.parse(call[1].body as string)
}

async function goLiveAndAsk(question: string) {
  await userEvent.click(await screen.findByRole('button', { name: 'Live' }))
  await userEvent.type(screen.getByRole('textbox', { name: 'Your question' }), question)
  await userEvent.click(screen.getByRole('button', { name: 'Send' }))
}

describe('ChatPage live mode', () => {
  beforeEach(() => logout.mockReset())
  afterEach(() => vi.unstubAllGlobals())

  it('is not offered in demo mode (no token)', async () => {
    fakeBackend(() => new Response(JSON.stringify(customerAnswer)))
    renderAs({ role: 'customer', customerId: 22 }, null)
    await screen.findByText('What is BMS?')
    expect(screen.queryByRole('button', { name: 'Live' })).not.toBeInTheDocument()
  })

  it('lets a customer ask, with their token, and shows no trace', async () => {
    fakeBackend(() => new Response(JSON.stringify(customerAnswer)))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')

    await goLiveAndAsk('my orders')

    expect(await screen.findByText('You have 1 order.')).toBeInTheDocument()
    expect(askBody()).toEqual({ question: 'my orders' }) // no customerId: the token decides
    const call = vi.mocked(fetch).mock.calls.find(([url]) => url === '/api/ask') as [string, RequestInit]
    expect((call[1].headers as Record<string, string>).Authorization).toBe('Bearer customer-token')
    expect(screen.queryByRole('button', { name: /execution trace/i })).not.toBeInTheDocument()
    expect(screen.queryByLabelText(/ask as/i)).not.toBeInTheDocument()
  })

  it('lets the developer pick a customer and shows the live trace', async () => {
    fakeBackend(() => new Response(JSON.stringify(devAnswer)))
    renderAs({ role: 'developer' }, 'dev-token')

    await userEvent.click(await screen.findByRole('button', { name: 'Live' }))
    const menu = await screen.findByRole('combobox')
    await within(menu).findByText('Customer 39: Bo Wu')
    await userEvent.selectOptions(menu, '39')
    await userEvent.type(screen.getByRole('textbox', { name: 'Your question' }), 'my orders')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))

    expect(await screen.findByText('You have 1 order.')).toBeInTheDocument()
    expect(askBody()).toEqual({ question: 'my orders', customerId: 39 })

    await userEvent.click(screen.getByRole('button', { name: /execution trace \(live/i }))
    expect(screen.getByText(/Fast path: get_customer_orders/)).toBeInTheDocument()
  })

  it('shows the reason when the system is not running', async () => {
    fakeBackend(() => new Response(JSON.stringify({ detail: 'The question-answering system is not running.' }), { status: 503 }))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')

    await goLiveAndAsk('my orders')

    expect(await screen.findByText(/Could not get an answer: The question-answering system is not running/)).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Your question' })).toBeEnabled()
  })

  it('logs out when the login has expired', async () => {
    fakeBackend(() => new Response(JSON.stringify({ detail: 'Login expired.' }), { status: 401 }))
    renderAs({ role: 'customer', customerId: 22 }, 'old-token')

    await goLiveAndAsk('my orders')

    await vi.waitFor(() => expect(logout).toHaveBeenCalled())
  })

  it('lists the questions asked live under "Your questions", newest last', async () => {
    fakeBackend(() => new Response(JSON.stringify(customerAnswer)))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')

    await goLiveAndAsk('my orders')
    await screen.findByText('You have 1 order.')
    expect(screen.getByRole('heading', { name: 'Sample questions' })).toBeInTheDocument()

    await userEvent.type(screen.getByRole('textbox', { name: 'Your question' }), 'order 1 status')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    await vi.waitFor(() => expect(screen.getAllByText('You have 1 order.')).toHaveLength(2))

    const list = screen.getByRole('heading', { name: 'Your questions' }).nextElementSibling as HTMLElement
    const items = within(list).getAllByRole('button').map((b) => b.textContent)
    expect(items).toEqual(['my orders', 'order 1 status'])
  })

  it('scrolls to a question when it is clicked in the list', async () => {
    fakeBackend(() => new Response(JSON.stringify(customerAnswer)))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')
    await goLiveAndAsk('my orders')
    await screen.findByText('You have 1 order.')

    const scrolled: Element[] = []
    const spy = vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(function (this: Element) {
      scrolled.push(this)
    })
    const list = screen.getByRole('heading', { name: 'Your questions' }).nextElementSibling as HTMLElement
    await userEvent.click(within(list).getByRole('button', { name: 'my orders' }))

    expect(scrolled.some((el) => el.textContent === 'my orders')).toBe(true)
    spy.mockRestore()
  })

  it('shows an unanswered question as such, and Clear empties the list', async () => {
    fakeBackend(() => new Response(JSON.stringify({ detail: 'down' }), { status: 503 }))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')
    await goLiveAndAsk('my orders')
    await screen.findByText(/Could not get an answer/)

    expect(screen.getByText('no answer')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear conversation' }))
    expect(screen.queryByRole('heading', { name: 'Your questions' })).not.toBeInTheDocument()
  })

  it('has no "Your questions" in replay mode', async () => {
    fakeBackend(() => new Response(JSON.stringify(customerAnswer)))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')
    await userEvent.click(await screen.findByText('What is BMS?'))

    expect(await screen.findByText('Battery Management System')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Your questions' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Questions' })).toBeInTheDocument()
  })

  it('puts a picked question in the box instead of replaying it', async () => {
    fakeBackend(() => new Response(JSON.stringify(customerAnswer)))
    renderAs({ role: 'customer', customerId: 22 }, 'customer-token')

    await userEvent.click(await screen.findByRole('button', { name: 'Live' }))
    await userEvent.click(screen.getByText('What is BMS?'))

    expect(screen.getByRole('textbox', { name: 'Your question' })).toHaveValue('What is BMS?')
    expect(screen.queryByText('Battery Management System')).not.toBeInTheDocument()
  })
})
