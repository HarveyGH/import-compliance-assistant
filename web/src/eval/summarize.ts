import type { EvalCase, QuestionType } from '../types'
import { TYPE_ORDER } from './labels'

// The numbers for one question type.
export type TypeSummary = {
  type: QuestionType
  count: number
  correctness: number // average correctness score, 0 to 1
}

// All the numbers the dashboard shows.
export type Summary = {
  total: number
  correctness: number // average correctness score, 0 to 1
  fullMarks: number // questions that scored 1
  faithfulness: number | null // average, or null if no question was scored
  faithfulnessCount: number // how many questions had a faithfulness score
  refusedByCode: number
  byType: TypeSummary[]
}

// The correctness score of one question; a missing score counts as 0.
export function correctnessOf(item: EvalCase): number {
  return item.correctness?.score ?? 0
}

// Add up a list of numbers and divide by how many there are.
function average(values: number[]): number {
  if (values.length === 0) return 0
  let sum = 0
  for (const v of values) sum += v
  return sum / values.length
}

// Turn the list of questions into the dashboard numbers.
// A "pure" function: the same input always gives the same output, and nothing else changes.
export function summarize(cases: EvalCase[]): Summary {
  // Faithfulness is missing (null) for some questions, so collect only the real scores.
  const faithScores: number[] = []
  for (const item of cases) {
    const score = item.faithfulness?.score
    if (score !== null && score !== undefined) faithScores.push(score)
  }

  const byType = TYPE_ORDER.map((type) => {
    const items = cases.filter((item) => item.type === type)
    return { type, count: items.length, correctness: average(items.map(correctnessOf)) }
  }).filter((row) => row.count > 0) // skip types that are not in the data

  return {
    total: cases.length,
    correctness: average(cases.map(correctnessOf)),
    fullMarks: cases.filter((item) => correctnessOf(item) === 1).length,
    faithfulness: faithScores.length > 0 ? average(faithScores) : null,
    faithfulnessCount: faithScores.length,
    refusedByCode: cases.filter((item) => item.refusedByCode !== null).length,
    byType,
  }
}

// 0.8947 -> "89%"
export function percent(value: number): string {
  return `${Math.round(value * 100)}%`
}
