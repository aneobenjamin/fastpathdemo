import { motion } from 'framer-motion'
import { Aurora } from '../components/Aurora'
import { LangToggle } from '../components/LangToggle'
import { Button, Logo, Neo4jLogo } from '../components/ui'
import { useI18n } from '../lib/i18n'

/** The bare address. Mostly the Presenter lands here; Participants arrive through the QR code, which carries the Event code. */
export function Home() {
  const { t } = useI18n()
  const go = (hash: string) => { window.location.hash = hash }
  return (
    <div className="relative min-h-dvh w-full overflow-hidden">
      <Aurora />
      <div className="relative z-10 mx-auto flex min-h-dvh max-w-5xl flex-col px-6 py-6 sm:px-10">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-4">
            <div className="hidden items-center gap-4 sm:flex">
              <Neo4jLogo size="sm" />
              <span className="h-6 w-px bg-white/15" />
            </div>
            <Logo size="sm" />
          </div>
          <LangToggle />
        </header>
        <main className="flex flex-1 items-center py-10">
          <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} className="w-full max-w-xl space-y-8">
            <div>
              <p className="font-mono text-sm uppercase tracking-[0.35em] text-mute">{t('event.new.eyebrow')}</p>
              <h1 className="mt-3 font-display text-5xl font-bold tracking-tight">{t('home.title')}</h1>
              <p className="mt-4 text-white/60">{t('home.hint')}</p>
            </div>
            <div className="flex flex-col gap-3 sm:flex-row">
              <Button size="lg" onClick={() => go('/novo')}>{t('home.create')}</Button>
              <Button size="lg" variant="ghost" onClick={() => go('/palco')}>{t('home.open')}</Button>
            </div>
            <p className="border-t border-white/10 pt-6 text-sm text-white/50">{t('home.participant')}</p>
          </motion.div>
        </main>
      </div>
    </div>
  )
}
