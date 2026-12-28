// An error answer from the back end, with its HTTP status:
// 401 = not logged in or the login expired, 403 = logged in but not allowed.
export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// Turn any non-OK answer into an ApiError carrying the back end's own message
// (FastAPI puts it in "detail"). An error answer may not be JSON, so a failed
// parse just means "no message".
export async function readAnswer<T>(response: Response): Promise<T> {
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    throw new ApiError(
      response.status,
      typeof detail === 'string' ? detail : `Request failed (${response.status})`,
    )
  }
  return data as T
}

// Send JSON to the back end and return its JSON answer.
// With a token, the request is made as the logged-in user.
export async function postJson<T>(url: string, body: unknown, token?: string): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  const response = await fetch(url, { method: 'POST', headers, body: JSON.stringify(body) })
  return readAnswer<T>(response)
}

// Ask the back end for something as the logged-in user.
// The token goes in the Authorization header; the back end decides what we may see.
export async function getJson<T>(url: string, token: string): Promise<T> {
  const response = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
  return readAnswer<T>(response)
}
