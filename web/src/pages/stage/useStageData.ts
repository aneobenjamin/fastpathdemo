import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, type PresenterApi } from '../../lib/api'
import type { AgaSession, Health, Job, Lobby, StageState } from '../../lib/types'

/** `onDenied` runs when the server stops accepting the Presenter code (so the Stage can ask for it again). */
export function useStageData(presenter: PresenterApi, onDenied: () => void) {
  const [health, setHealth] = useState<Health | null>(null)
  const [session, setSession] = useState<AgaSession | null>(null)
  const [online, setOnline] = useState(true)
  const [state, setState] = useState<StageState | null>(null)
  const [lobby, setLobby] = useState<Lobby | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const lastStatus = useRef<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const s = await presenter.state()
      setState(s)
      setJob((current) => (current?.status === 'running' ? current : s.job))
      setOnline(true)
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) onDenied()
      else setOnline(false)
    }
  }, [presenter, onDenied])

  useEffect(() => {
    const tick = () => {
      api
        .health()
        .then((h) => {
          setHealth(h)
          setOnline(true)
        })
        .catch(() => setOnline(false))
      presenter
        .session()
        .then(setSession)
        .catch((e) => e instanceof ApiError && e.status === 403 && onDenied())
    }
    tick()
    refresh()
    const id = window.setInterval(tick, 5000)
    return () => window.clearInterval(id)
  }, [refresh, presenter, onDenied])

  useEffect(() => {
    const tick = () =>
      presenter
        .lobby()
        .then(setLobby)
        .catch((e) => e instanceof ApiError && e.status === 403 && onDenied())
    tick()
    const id = window.setInterval(tick, 2000)
    return () => window.clearInterval(id)
  }, [presenter, onDenied])

  useEffect(() => {
    if (job?.status !== 'running') return
    const id = window.setInterval(async () => {
      const j = await presenter.job().catch(() => null)
      if (j) setJob({ ...j })
    }, 700)
    return () => window.clearInterval(id)
  }, [job?.status, presenter])

  useEffect(() => {
    if (lastStatus.current === 'running' && job?.status === 'done') refresh()
    lastStatus.current = job?.status ?? null
  }, [job?.status, refresh])

  const run = useCallback(async () => {
    try {
      setJob({ ...(await presenter.run()) })
    } catch (e) {
      // Already running (another Stage tab started it): just follow that run.
      if (e instanceof ApiError && e.status === 409 && e.message === 'i18n:run_in_progress') setJob({ ...(await presenter.job()) })
      else throw e
    }
  }, [presenter])

  return { health, session, online, state, lobby, job, refresh, run }
}

export type StageData = ReturnType<typeof useStageData>
