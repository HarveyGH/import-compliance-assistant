import type { QuestionType } from '../types'

// Readable names for the question types, in the order they are shown.
export const TYPE_LABELS: Record<QuestionType, string> = {
  single_hop: 'Single-hop',
  multi_hop: 'Multi-hop',
  doc_detail: 'Document detail',
  unanswerable: 'Unanswerable',
  cross_source: 'Cross-source',
  isolation: 'Isolation',
  self: 'Own data',
}

// The same types as a list, so we can loop over them in a fixed order.
export const TYPE_ORDER = Object.keys(TYPE_LABELS) as QuestionType[]
