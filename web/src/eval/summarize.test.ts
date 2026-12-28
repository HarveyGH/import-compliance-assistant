import { describe, expect, it } from 'vitest'
import { fakeCase } from '../test/fakeCases'
import { percent, summarize } from './summarize'

describe('summarize', () => {
  // Four made-up questions: two single-hop (1 and 0.5), one multi-hop (0),
  // one isolation that was refused by code and has no faithfulness score.
  const cases = [
    fakeCase({ id: 'a', type: 'single_hop', correctness: { score: 1, reason: '' } }),
    fakeCase({ id: 'b', type: 'single_hop', correctness: { score: 0.5, reason: '' } }),
    fakeCase({
      id: 'c',
      type: 'multi_hop',
      correctness: { score: 0, reason: '' },
      faithfulness: { score: 0.5, reason: '' },
    }),
    fakeCase({
      id: 'd',
      type: 'isolation',
      correctness: { score: 1, reason: '' },
      faithfulness: null,
      refusedByCode: 'customer id 26',
    }),
  ]
  const summary = summarize(cases)

  it('averages the correctness of all questions', () => {
    expect(summary.total).toBe(4)
    expect(summary.correctness).toBe(0.625) // (1 + 0.5 + 0 + 1) / 4
    expect(summary.fullMarks).toBe(2)
  })

  it('skips questions without a faithfulness score', () => {
    expect(summary.faithfulnessCount).toBe(3)
    expect(summary.faithfulness).toBeCloseTo((1 + 1 + 0.5) / 3)
  })

  it('counts the questions refused by code', () => {
    expect(summary.refusedByCode).toBe(1)
  })

  it('groups by question type, leaving out types with no questions', () => {
    expect(summary.byType).toEqual([
      { type: 'single_hop', count: 2, correctness: 0.75 },
      { type: 'multi_hop', count: 1, correctness: 0 },
      { type: 'isolation', count: 1, correctness: 1 },
    ])
  })

  it('formats a share as a whole percent', () => {
    expect(percent(0.8947)).toBe('89%')
  })
})
