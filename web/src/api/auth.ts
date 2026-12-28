import type { User } from '../types'
import { postJson } from './client'

// The user as the back end sends it (see User in api/security.py).
type ApiUser = {
  role: 'customer' | 'developer'
  customerId: number | null
  name: string | null
}

type LoginResult = { token: string; user: ApiUser }

// Turn the back end's user into the front end's User type.
function toUser(apiUser: ApiUser): User {
  if (apiUser.role === 'developer') return { role: 'developer', name: apiUser.name }
  // The back end always sends an id for a customer.
  return { role: 'customer', customerId: apiUser.customerId ?? 0, name: apiUser.name }
}

export async function loginCustomer(
  email: string,
  password: string,
): Promise<{ user: User; token: string }> {
  const result = await postJson<LoginResult>('/api/login/customer', { email, password })
  return { user: toUser(result.user), token: result.token }
}

export async function loginDeveloper(password: string): Promise<{ user: User; token: string }> {
  const result = await postJson<LoginResult>('/api/login/developer', { password })
  return { user: toUser(result.user), token: result.token }
}
