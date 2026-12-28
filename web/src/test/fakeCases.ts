import type { EvalCase } from '../types'

// Build one made-up question for the tests. Only the fields a test cares about
// need to be given; everything else gets a harmless default.
export function fakeCase(fields: Partial<EvalCase> & { id: string }): EvalCase {
  return {
    type: 'single_hop',
    lang: 'en',
    question: `Question ${fields.id}`,
    answer: `Answer ${fields.id}`,
    expected: 'Expected answer',
    customerId: 1,
    refusedByCode: null,
    usedReact: false,
    toolsCalled: ['search_documents'],
    retrieved: ['[guide.md] Some retrieved text'],
    evidence: { found: 1, total: 1 },
    correctness: { score: 1, reason: 'Correct' },
    faithfulness: { score: 1, reason: 'Backed by the text' },
    ...fields,
  }
}
