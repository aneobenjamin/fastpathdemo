import type { Lang } from './i18n'

const STORAGE_KEY = 'fastpath.events'
const CURRENT_KEY = 'fastpath.currentEvent'

type SavedEvent = { title: string; presenterCode: string; savedAt: number }

function readAll(): Record<string, SavedEvent> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}') as Record<string, SavedEvent>
  } catch {
    return {}
  }
}

/** The browser keeps the Presenter code so the same laptop reopens the Event without retyping it. */
export function saveEvent(eventCode: string, title: string, presenterCode: string) {
  const all = readAll()
  all[eventCode] = { title, presenterCode, savedAt: Date.now() }
  localStorage.setItem(STORAGE_KEY, JSON.stringify(all))
  localStorage.setItem(CURRENT_KEY, eventCode)
}

export function savedPresenterCode(eventCode: string): string | null {
  return readAll()[eventCode]?.presenterCode ?? null
}

export function currentEventCode(): string | null {
  return localStorage.getItem(CURRENT_KEY)
}

/** The page the Participant opens from the QR code: the official page, with the Event code in the hash. */
export function joinUrl(eventCode: string, lang?: Lang): string {
  const base = (import.meta.env.VITE_PUBLIC_URL as string | undefined) || `${window.location.origin}${window.location.pathname}`
  const url = new URL(base)
  if (lang) url.searchParams.set('lang', lang)
  url.hash = `/e/${eventCode}`
  return url.toString()
}
