import type { CustomerOption, LiveAnswer } from '../types'
import { getJson, postJson } from './client'

// Ask the real system one question. The back end decides whose data may be used:
// a customer always asks as themselves; the developer passes the customer to ask as.
export function askQuestion(token: string, question: string, customerId?: number): Promise<LiveAnswer> {
  return postJson<LiveAnswer>('/api/ask', { question, customerId }, token)
}

// Developer only: the customers to choose from.
export function getCustomers(token: string): Promise<CustomerOption[]> {
  return getJson<CustomerOption[]>('/api/customers', token)
}
