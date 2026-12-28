import { describe, expect, it } from 'vitest'
import { fakeCase } from '../test/fakeCases'
import { visibleCases } from './visibleCases'

describe('visibleCases', () => {
  const cases = [
    fakeCase({ id: 'doc', type: 'single_hop', customerId: 1 }),
    fakeCase({ id: 'mine', type: 'self', customerId: 22 }),
    fakeCase({ id: 'other', type: 'cross_source', customerId: 39 }),
  ]

  it('shows the developer every question', () => {
    const ids = visibleCases(cases, { role: 'developer' }).map((c) => c.id)
    expect(ids).toEqual(['doc', 'mine', 'other'])
  })

  it("shows a customer the document questions and their own, not another customer's", () => {
    const ids = visibleCases(cases, { role: 'customer', customerId: 22 }).map((c) => c.id)
    expect(ids).toEqual(['doc', 'mine'])
  })

  it('shows the demo customer (id 0) only the document questions', () => {
    const ids = visibleCases(cases, { role: 'customer', customerId: 0 }).map((c) => c.id)
    expect(ids).toEqual(['doc'])
  })
})
