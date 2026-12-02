import type { Lang } from './i18n'
import type { NoteEvent } from './notes'
import type { AgaSession, AskResult, Composition, Health, Job, Lobby, Mode, MyResult, StageState, Verdict } from './types'

const params = new URLSearchParams(window.location.search)
export const API_URL = (params.get('api') || import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')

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
  explain: (a: string, b: string, mode: Mode, lang: Lang) =>
    post<{ text: string; scores: { cosine: number; euclidean: number; score: number }; verdict: Verdict }>('/api/explain', { a, b, mode, lang }),
  compose: (tribeId: string) => post<Composition>('/api/compose', { tribeId }),
  ask: (question: string, lang: Lang) => post<AskResult>('/api/ask', { question, lang }),
  suggestions: (lang: Lang) => call<string[]>(`/api/ask/suggestions?lang=${lang}`),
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
    endSession: () => call<{ deleted: boolean }>(`${base}/session`, { method: 'DELETE', headers }),
  }
}

export type PresenterApi = ReturnType<typeof presenterApi>
