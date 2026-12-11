import { useState } from 'react'
import { useI18n } from '../lib/i18n'
import { Button } from './ui'

/** Copies the Participant link, for people who cannot scan the QR code (or are on a computer). */
export function CopyLink({ url }: { url: string }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    ;(document.activeElement as HTMLElement | null)?.blur()
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      window.prompt(t('event.copyLink'), url)
    }
  }
  return (
    <Button size="sm" variant="soft" onClick={() => void copy()}>
      {copied ? t('event.linkCopied') : t('event.copyLink')}
    </Button>
  )
}
