export interface ApiErrorPayload {
  statusCode: number
  code: string
  message: string
  fieldErrors?: Record<string, string>
  requestId?: string
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fieldErrors: Record<string, string>
  readonly requestId?: string

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message)
    this.name = 'ApiError'
    this.status = status
    this.code = payload.code
    this.fieldErrors = payload.fieldErrors ?? {}
    this.requestId = payload.requestId
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const response = await fetch(`/api${path}`, { ...init, headers, credentials: 'include' })
  if (response.status === 204) return undefined as T
  const isJson = response.headers.get('content-type')?.includes('application/json')
  const payload: unknown = isJson ? await response.json() : await response.text()
  if (!response.ok) {
    const fallback: ApiErrorPayload = {
      statusCode: response.status,
      code: 'REQUEST_FAILED',
      message: typeof payload === 'string' ? payload : `Ошибка ${response.status}`,
    }
    throw new ApiError(response.status, typeof payload === 'object' && payload ? payload as ApiErrorPayload : fallback)
  }
  return payload as T
}

export function jsonBody(value: unknown): Pick<RequestInit, 'body'> {
  return { body: JSON.stringify(value) }
}
