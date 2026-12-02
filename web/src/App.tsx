import { lazy, Suspense, useEffect, useState } from 'react'
import { NewEvent } from './pages/NewEvent'
import { Notice, Participant } from './pages/Participant'
import { useI18n } from './lib/i18n'

const Stage = lazy(() => import('./pages/stage/Stage').then((m) => ({ default: m.Stage })))

const route = () => (window.location.hash.replace(/^#\/?/, '') || '').split('?')[0]

export default function App() {
  const [path, setPath] = useState(route())
  useEffect(() => {
    const onHash = () => setPath(route())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  if (path === 'novo') return <NewEvent />
  if (path === 'palco') {
    return (
      <Suspense fallback={<div className="h-dvh bg-ink" />}>
        <Stage />
      </Suspense>
    )
  }
  const joining = /^e\/([A-Za-z0-9]+)\/?$/.exec(path)
  if (joining) return <Participant eventCode={joining[1].toUpperCase()} />
  return <NoEvent />
}

/** Opened without an Event code (the bare address): there is nothing to join yet. */
function NoEvent() {
  const { t } = useI18n()
  return (
    <Notice title={t('p.noEventTitle')} text={t('p.noEventText')}>
      <a href="#/novo" className="text-sm text-white/55 underline underline-offset-4">
        {t('p.noEventPresenter')}
      </a>
    </Notice>
  )
}
