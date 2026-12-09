import { useEffect, useState } from 'react'
import { Home } from './pages/Home'
import { NewEvent } from './pages/NewEvent'
import { Participant } from './pages/Participant'
import { StageGate } from './pages/StageGate'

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
  return <Home />
}
