import { motion } from 'framer-motion'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { Aurora } from '../components/Aurora'
import { LangToggle } from '../components/LangToggle'
import { Button, Logo, Neo4jLogo, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { currentEventCode, savedPresenterCode, saveEvent } from '../lib/events'
import { useI18n } from '../lib/i18n'

const Stage = lazy(() => import('./stage/Stage').then((m) => ({ default: m.Stage })))

type Opened = { eventCode: string; presenterCode: string }

/**
 * Opens the Stage of an Event. The Presenter code comes from this browser when it already knows it
 * (the laptop that created the Event); otherwise the Presenter types both codes.
 */
export function StageGate({ eventCode }: { eventCode: string | null }) {
  const { t, err } = useI18n()
  const startCode = (eventCode ?? currentEventCode() ?? '').toUpperCase()
  const [code, setCode] = useState(startCode)
  const [presenterCode, setPresenterCode] = useState(startCode ? (savedPresenterCode(startCode) ?? '') : '')
  const [opened, setOpened] = useState<Opened | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const triedSaved = useRef(false)

  const open = useCallback(
    async (rawCode: string, rawPresenter: string) => {
      const eventCodeValue = rawCode.trim().toUpperCase()
      const presenterValue = rawPresenter.trim()
      if (!eventCodeValue || !presenterValue || busy) return
      setBusy(true)
      setError(null)
      try {
        const event = await api.verifyEvent(eventCodeValue, presenterValue)
        saveEvent(event.code, event.title, presenterValue)
        window.history.replaceState(null, '', `#/palco/${event.code}`)
        setOpened({ eventCode: event.code, presenterCode: presenterValue })
      } catch (e) {
        setError(err(e instanceof Error ? e.message : String(e)))
      } finally {
        setBusy(false)
      }
    },
    [busy, err],
  )

  useEffect(() => {
    if (triedSaved.current || !startCode || !presenterCode) return
    triedSaved.current = true
    void open(startCode, presenterCode)
  }, [startCode, presenterCode, open])

  const denied = useCallback(() => {
    setOpened(null)
    setError(err('i18n:presenter_code_invalid'))
  }, [err])

  if (opened) {
    return (
      <Suspense fallback={<div className="h-dvh bg-ink" />}>
        <Stage eventCode={opened.eventCode} presenterCode={opened.presenterCode} onDenied={denied} />
      </Suspense>
    )
  }

  return (
    <div className="relative min-h-dvh w-full overflow-hidden">
      <Aurora />
      <div className="relative z-10 mx-auto flex min-h-dvh max-w-5xl flex-col px-6 py-6 sm:px-10">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-4">
            <Neo4jLogo size="sm" />
            <span className="h-6 w-px bg-white/15" />
            <Logo size="sm" />
          </div>
          <LangToggle />
        </header>
        <main className="flex flex-1 items-center py-10">
          <motion.form
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            onSubmit={(e) => {
              e.preventDefault()
              void open(code, presenterCode)
            }}
            className="w-full max-w-xl space-y-6"
          >
            <div>
              <p className="font-mono text-sm uppercase tracking-[0.35em] text-mute">{t('event.new.eyebrow')}</p>
              <h1 className="mt-3 font-display text-5xl font-bold tracking-tight">{t('stage.gate.title')}</h1>
              <p className="mt-4 text-white/60">{t('stage.gate.hint')}</p>
            </div>
            <label className="block space-y-2">
              <span className="font-mono text-xs uppercase tracking-[0.25em] text-mute">{t('event.made.eventCode')}</span>
              <input
                value={code}
                onChange={(e) => setCode(e.target.value.toUpperCase())}
                maxLength={8}
                autoComplete="off"
                autoCapitalize="characters"
                className="w-full rounded-2xl border border-white/12 bg-white/5 px-5 py-4 font-mono text-xl tracking-[0.2em] outline-none focus:border-white/40"
              />
            </label>
            <label className="block space-y-2">
              <span className="font-mono text-xs uppercase tracking-[0.25em] text-mute">{t('event.made.presenterCode')}</span>
              <input
                value={presenterCode}
                onChange={(e) => setPresenterCode(e.target.value)}
                type="password"
                autoComplete="off"
                className="w-full rounded-2xl border border-white/12 bg-white/5 px-5 py-4 font-mono text-xl tracking-[0.2em] outline-none focus:border-white/40"
              />
            </label>
            {error && (
              <p role="alert" className="text-sm text-[#FF6B8B]">
                {error}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-4">
              <Button size="lg" disabled={!code.trim() || !presenterCode.trim() || busy} onClick={() => void open(code, presenterCode)}>
                {busy ? (
                  <>
                    <Spinner /> {t('stage.gate.opening')}
                  </>
                ) : (
                  t('stage.gate.open')
                )}
              </Button>
              <a href="#/novo" className="text-sm text-white/55 underline underline-offset-4">
                {t('stage.gate.create')}
              </a>
            </div>
          </motion.form>
        </main>
      </div>
    </div>
  )
}
