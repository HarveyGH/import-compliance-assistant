import type { User } from '../types'

// The id given to the demo customer in the public version of the site,
// where no real customer's questions are published. No real customer has id 0.
export const DEMO_CUSTOMER_ID = 0

// A short label for the nav bar and the login page, e.g. "Customer 22" or "Ana (Customer 22)".
export function describeUser(user: User): string {
  // After checking role, TypeScript knows which kind of user this is,
  // so user.customerId is allowed only in the customer branch.
  if (user.role === 'developer') return 'Developer'
  if (user.customerId === DEMO_CUSTOMER_ID) return 'Demo customer'
  if (user.name) return `${user.name} (Customer ${user.customerId})`
  return `Customer ${user.customerId}`
}
