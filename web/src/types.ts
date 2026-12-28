// Shared data types for the whole app.
// Each shape is defined once here; files that need it import it.

// One chat bubble.
export type Message = {
  id: number
  role: 'user' | 'assistant'
  text: string
  caseId?: string // optional: the question an answer came from, for the execution trace
  live?: LiveAnswer // optional: a live answer from the back end (developer: with its trace)
  pending?: boolean // optional: waiting for the live answer
  streaming?: boolean // optional: the live answer is still being written (words arriving)
  failed?: boolean // optional: the live request failed; text holds the reason
  asked?: boolean // optional: a question the user asked in live mode (listed under "Your questions")
}

// ---------- Live mode: POST /api/ask (see AskResult in api/main.py) ----------

// One tool call the system made while answering (recorded by turn_trace.py).
export type LiveToolCall = {
  name: string
  args: unknown
  result?: unknown
  error?: string
}

// How the system handled one live question. Only the developer receives it.
export type LiveTrace = {
  question: string
  question_routed: string | null // after "this product" was replaced by its name
  route: { tool: string | null; args: unknown } | null
  refused: string | null // why the question was refused in code, if it was
  tool_calls: LiveToolCall[]
  react: unknown[] | null // steps of the ReAct fallback, if it ran
  react_error?: string
}

export type LiveAnswer = {
  answer: string
  label: string | null // "Assistant", or "Assistant (LLM error: ...)"; developer only
  trace: LiveTrace | null // developer only
  askedAs: number | null // developer only: the customer the question was asked as
  seconds: number | null // developer only
}

// One entry of the developer's "ask as" menu (GET /api/customers).
export type CustomerOption = { customerId: number; name: string }


// Who is using the site. In this demo the role is only switched in the browser.
// A customer always has an id; the developer does not.
export type User =
  | { role: 'customer'; customerId: number; name?: string | null }
  | { role: 'developer'; name?: string | null }



// ---------- eval.json, written by benchmark/deepeval/export_web_data.py ----------

// The seven kinds of test questions.
export type QuestionType =
  | 'single_hop'
  | 'multi_hop'
  | 'doc_detail'
  | 'unanswerable'
  | 'cross_source'
  | 'isolation'
  | 'self'

// One score given by the judge model.
export type Score = {
  score: number | null // correctness: 0 / 0.5 / 1; faithfulness: 0 to 1
  reason: string | null // the judge's explanation
}

// One test question and everything recorded about it.
export type EvalCase = {
  id: string
  type: QuestionType
  lang: 'zh' | 'en' | null
  question: string
  answer: string
  expected: string
  customerId: number | null
  refusedByCode: string | null // why the system refused to answer, if it did
  usedReact: boolean
  toolsCalled: string[]
  retrieved: string[]
  evidence: { found: number; total: number }
  correctness: Score | null
  faithfulness: Score | null
}

// The whole file.
export type EvalData = {
  judge: string
  public: boolean
  cases: EvalCase[]
}
