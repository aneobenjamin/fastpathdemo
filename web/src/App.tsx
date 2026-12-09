import { useEffect, useState } from 'react'
import { NewEvent } from './pages/NewEvent'
import { Notice, Participant } from './pages/Participant'
import { StageGate } from './pages/StageGate'
import { useI18n } from './lib/i18n'

const route = () => (window.location.hash.replace(/^#\/?/, '') || '').split('?')[0]

export default function App() {
  const [path, setPath] = useState(route())
  useEffect(() => {
    const onHash = () => setPath(route())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  if (path === 'novo') return <NewEvent />
  const stage = /^palco(?:\/([A-Za-z0-9]+))?\/?$/.exec(path)
  if (stage) return <StageGate key={stage[1] ?? ''} eventCode={stage[1]?.toUpperCase() ?? null} />
  const joining = /^e\/([A-Za-z0-9]+)\/?$/.exec(path)
  if (joining) return <Participant eventCode={joining[1].toUpperCase()} />
  return <NoEvent />
}

/** Opened without an Event code (the bare address): there is nothing to join yet. */
function NoEvent() {
  const { t } = useI18n()
  return (
    <Notice title={t('p.noEventTitle')} text={t('p.noEventText')}>
      <div className="flex flex-col items-start gap-3">
        <a href="#/novo" className="text-sm text-white/55 underline underline-offset-4">
          {t('p.noEventPresenter')}
        </a>
        <a href="#/palco" className="text-sm text-white/55 underline underline-offset-4">
          {t('p.noEventOpen')}
        </a>
      </div>
    </Notice>
  )
}
