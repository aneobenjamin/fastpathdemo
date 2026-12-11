import { motion } from 'framer-motion'
import { QRCodeSVG } from 'qrcode.react'
import { useState } from 'react'
import { Aurora } from '../components/Aurora'
import { CopyLink } from '../components/CopyLink'
import { LangToggle } from '../components/LangToggle'
import { Button, Logo, Neo4jLogo, Spinner } from '../components/ui'
import { api, type CreatedEvent } from '../lib/api'
import { joinUrl, saveEvent } from '../lib/events'
import { useI18n } from '../lib/i18n'

/** Presenter page: create an Event, show its two codes and the QR code the audience scans. */
export function NewEvent() {
  const { t, err } = useI18n()
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [created, setCreated] = useState<CreatedEvent | null>(null)

  const create = async () => {
    if (!title.trim() || busy) return
    setBusy(true)
    setError(null)
    try {
      const event = await api.createEvent(title)
      saveEvent(event.eventCode, event.title, event.presenterCode)
      setCreated(event)
    } catch (e) {
      setError(err(e instanceof Error ? e.message : String(e)))
    } finally {
      setBusy(false)
    }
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
          {created ? <Created event={created} onAnother={() => { setCreated(null); setTitle('') }} /> : (
            <motion.form
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              onSubmit={(e) => { e.preventDefault(); void create() }}
              className="w-full max-w-xl space-y-6"
            >
              <div>
                <p className="font-mono text-sm uppercase tracking-[0.35em] text-mute">{t('event.new.eyebrow')}</p>
                <h1 className="mt-3 font-display text-5xl font-bold tracking-tight">{t('event.new.title')}</h1>
                <p className="mt-4 text-white/60">{t('event.new.hint')}</p>
              </div>
              <label className="block space-y-2">
                <span className="font-mono text-xs uppercase tracking-[0.25em] text-mute">{t('event.new.label')}</span>
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  maxLength={200}
                  placeholder={t('event.new.placeholder')}
                  autoFocus
                  className="w-full rounded-2xl border border-white/12 bg-white/5 px-5 py-4 font-display text-xl outline-none focus:border-white/40"
                />
              </label>
              {error && <p role="alert" className="text-sm text-[#FF6B8B]">{error}</p>}
              <div className="flex flex-wrap items-center gap-4">
                <Button size="lg" disabled={!title.trim() || busy} onClick={() => void create()}>
                  {busy ? <><Spinner /> {t('event.new.creating')}</> : t('event.new.create')}
                </Button>
                <a href="#/palco" className="text-sm text-white/55 underline underline-offset-4">
                  {t('event.new.open')}
                </a>
              </div>
            </motion.form>
          )}
        </main>
      </div>
    </div>
  )
}

function Created({ event, onAnother }: { event: CreatedEvent; onAnother: () => void }) {
  const { t, lang } = useI18n()
  const [saved, setSaved] = useState(false)
  const url = joinUrl(event.eventCode, lang)
  return (
    <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="grid w-full gap-10 md:grid-cols-[auto_minmax(0,1fr)] md:items-center">
      <div className="flex flex-col items-center gap-4">
        <div className="rounded-[32px] p-[3px]" style={{ background: 'linear-gradient(135deg,#2EC4FF,#9B5CFF,#FF4FD8)' }}>
          <div className="rounded-[30px] bg-white p-5 shadow-[0_0_100px_rgba(155,92,255,.5)]">
            <QRCodeSVG value={url} size={260} bgColor="#ffffff" fgColor="#05040b" level="M" />
          </div>
        </div>
        <p className="font-mono text-xs uppercase tracking-[0.25em] text-mute">{t('event.made.scan')}</p>
        <CopyLink url={url} />
      </div>

      <div className="space-y-6">
        <div>
          <p className="font-mono text-sm uppercase tracking-[0.35em] text-mute">{t('event.made.title')}</p>
          <h1 className="mt-2 font-display text-4xl font-bold tracking-tight">{event.title}</h1>
        </div>

        <CodeBox label={t('event.made.eventCode')} value={event.eventCode} />
        <CodeBox label={t('event.made.presenterCode')} value={event.presenterCode} secret />

        <p className="text-sm text-white/65">{t('event.made.once')}</p>
        <p className="text-xs text-white/40">{t('event.made.browser')}</p>

        <label className="flex items-center gap-3 text-sm">
          <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} className="h-4 w-4 accent-[#9B5CFF]" />
          {t('event.made.saved')}
        </label>

        <div className="flex flex-wrap gap-3">
          <Button disabled={!saved} onClick={() => { window.location.hash = `/palco/${event.eventCode}` }}>
            {t('event.made.openStage')}
          </Button>
          <Button variant="ghost" onClick={onAnother}>
            {t('event.made.another')}
          </Button>
        </div>
      </div>
    </motion.div>
  )
}

function CodeBox({ label, value, secret }: { label: string; value: string; secret?: boolean }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard blocked: the code is on screen to copy by hand */
    }
  }
  return (
    <div className={`rounded-2xl border px-5 py-4 ${secret ? 'border-[#FFD23F]/40 bg-[#FFD23F]/5' : 'border-white/12 bg-white/5'}`}>
      <p className="font-mono text-[11px] uppercase tracking-[0.25em] text-mute">{label}</p>
      <div className="mt-1 flex items-center justify-between gap-4">
        <span className="select-all font-mono text-2xl font-semibold tracking-[0.12em]">{value}</span>
        <Button size="sm" variant="soft" onClick={() => void copy()}>
          {copied ? t('event.made.copied') : t('event.made.copy')}
        </Button>
      </div>
    </div>
  )
}
