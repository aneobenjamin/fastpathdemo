import type { Lang } from './i18n'
import type { NoteEvent } from './notes'
import type { AgaSession, AskResult, Composition, Explanation, Health, Job, Lobby, Mode, MyResult, StageState } from './types'

// In production this page is served by the API itself, so the calls go to the same origin (an empty prefix).
// `?api=` would let a link make this page talk to a stranger's server (and the Presenter type the Presenter code
// into it), so only a development build reads it. `VITE_API_URL` is fixed at build time, never by the visitor.
const fromQuery = import.meta.env.DEV ? new URLSearchParams(window.location.search).get('api') : null
const devDefault = import.meta.env.DEV ? 'http://localhost:8000' : ''
export const API_URL = (fromQuery || import.meta.env.VITE_API_URL || devDefault).replace(/\/$/, '')

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    })
  } catch {
    throw new ApiError('i18n:network_error', 0)
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new ApiError(typeof body.detail === 'string' ? body.detail : `${res.status} ${res.statusText}`, res.status)
  }
  return res.json() as Promise<T>
}

const post = <T>(path: string, body: unknown = {}) => call<T>(path, { method: 'POST', body: JSON.stringify(body) })

export type PublicEvent = { code: string; title: string; status: 'open' | 'closed'; performances: number }
export type CreatedEvent = { eventCode: string; presenterCode: string; title: string }

export const api = {
  createEvent: (title: string) => post<CreatedEvent>('/api/events', { title }),
  getEvent: (code: string) => call<PublicEvent>(`/api/events/${encodeURIComponent(code)}`),
  /** The Presenter proves the Presenter code. It travels in a header, never in the URL. */
  verifyEvent: (code: string, presenterCode: string) =>
    call<PublicEvent>(`/api/events/${encodeURIComponent(code)}/verify`, { method: 'POST', headers: { 'X-Presenter-Code': presenterCode } }),
  /** The Participant sends a Performance. The id is created by the server. */
  sendPerformance: (code: string, name: string, notes: NoteEvent[]) =>
    post<{ id: string }>(`/api/events/${encodeURIComponent(code)}/performances`, { name, notes }),
  /** null when the server does not know this Performance in this Event (for example, it was cleared). */
  myResult: async (code: string, id: string): Promise<MyResult | null> => {
    try {
      return await call<MyResult>(`/api/events/${encodeURIComponent(code)}/performances/${encodeURIComponent(id)}/result`)
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null
      throw e
    }
  },
  health: () => call<Health>('/api/health'),
}

/** The calls only the Presenter of one Event may make. The Presenter code travels in a header, never in the URL. */
export function presenterApi(eventCode: string, presenterCode: string) {
  const base = `/api/events/${encodeURIComponent(eventCode)}`
  const headers = { 'X-Presenter-Code': presenterCode }
  const get = <T>(path: string) => call<T>(`${base}${path}`, { headers })
  const send = <T>(path: string, body: unknown) => call<T>(`${base}${path}`, { method: 'POST', headers, body: JSON.stringify(body) })
  return {
    lobby: () => get<Lobby>('/lobby'),
    state: () => get<StageState>('/state'),
    run: () => send<Job>('/run', {}),
    job: () => get<Job>('/job'),
    seed: (perArchetype = 6) => send<{ bots: number }>('/seed', { perArchetype }),
    reset: (keepBots = true) => send<{ removed: number }>('/reset', { keepBots }),
    close: () => send<{ status: string }>('/close', {}),
    reopen: () => send<{ status: string }>('/reopen', {}),
    session: () => get<AgaSession>('/session'),
    warmup: () => send<{ status: string }>('/session/warmup', {}),
    /** The AI layer of this Event. `llmLimited` is true when the Event used up its model calls and the text is rule-based. */
    explain: (a: string, b: string, mode: Mode, lang: Lang) => send<Explanation>('/explain', { a, b, mode, lang }),
    compose: (tribeId: string) => send<Composition>('/compose', { tribeId }),
    ask: (question: string, lang: Lang) => send<AskResult>('/ask', { question, lang }),
    suggestions: (lang: Lang) => get<string[]>(`/ask/suggestions?lang=${lang}`),
    endSession: () => call<{ deleted: boolean }>(`${base}/session`, { method: 'DELETE', headers }),
  }
}

export type PresenterApi = ReturnType<typeof presenterApi>
