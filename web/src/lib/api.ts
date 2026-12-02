import type { Lang } from './i18n'
import type { AskResult, Composition, Health, Job, Lobby, Mode, StageState, Verdict } from './types'

const params = new URLSearchParams(window.location.search)
export const API_URL = (params.get('api') || import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.detail || `${res.status} ${res.statusText}`)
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
  health: () => call<Health>('/api/health'),
  lobby: () => call<Lobby>('/api/lobby'),
  state: () => call<StageState>('/api/state'),
  job: () => call<Job>('/api/job'),
  run: () => post<Job>('/api/run'),
  warmup: () => post<{ session: string }>('/api/session/warmup'),
  deleteSession: () => call<{ deleted: boolean }>('/api/session', { method: 'DELETE' }),
  explain: (a: string, b: string, mode: Mode, lang: Lang) =>
    post<{ text: string; scores: { cosine: number; euclidean: number; score: number }; verdict: Verdict }>('/api/explain', { a, b, mode, lang }),
  compose: (tribeId: string) => post<Composition>('/api/compose', { tribeId }),
  ask: (question: string, lang: Lang) => post<AskResult>('/api/ask', { question, lang }),
  suggestions: (lang: Lang) => call<string[]>(`/api/ask/suggestions?lang=${lang}`),
  seed: (perArchetype = 6) => post<{ bots: number }>('/api/seed', { perArchetype }),
  reset: (keepBots = true) => post<{ removed: number }>('/api/reset', { keepBots }),
}
