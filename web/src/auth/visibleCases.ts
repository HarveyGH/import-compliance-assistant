import type { EvalCase, QuestionType, User } from '../types'

// Question types that belong to one customer's own data.
// The other types (single_hop, multi_hop, doc_detail, unanswerable) are about
// the public documents, so every customer may see them.
export const CUSTOMER_TYPES: QuestionType[] = ['cross_source', 'isolation', 'self']

// The questions this user is allowed to pick in the chat.
// Developer: all of them. Customer: the document questions plus their own.
// (Only a display rule. Real protection needs the back end, in phase 2.)
export function visibleCases(cases: EvalCase[], user: User): EvalCase[] {
  if (user.role === 'developer') return cases

  return cases.filter(
    (item) => !CUSTOMER_TYPES.includes(item.type) || item.customerId === user.customerId,
  )
}
