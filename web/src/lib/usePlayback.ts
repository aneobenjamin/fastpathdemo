import { useCallback, useEffect, useRef, useState } from 'react'
import { playSequence, type Playback, type Voice } from './audio'
import type { NoteEvent } from './notes'

/** Plays a melody and exposes a smooth playhead (ms) plus the index of the current note. */
export function usePlayback(voice: Voice = 'main') {
  const [playing, setPlaying] = useState(false)
  const [playhead, setPlayhead] = useState<number | null>(null)
  const [activeIndex, setActiveIndex] = useState<number | null>(null)
  const pb = useRef<Playback | null>(null)
  const raf = useRef(0)

  const reset = useCallback(() => {
    pb.current = null
    cancelAnimationFrame(raf.current)
    setPlaying(false)
    setPlayhead(null)
    setActiveIndex(null)
  }, [])

  const stop = useCallback(() => {
    pb.current?.stop()
    reset()
  }, [reset])

  /** `alongside` keeps other melodies playing; only the Duel's "together" uses it. */
  const play = useCallback(
    (notes: NoteEvent[], onEnd?: () => void, { alongside = false } = {}) => {
      stop()
      if (!notes.length) return
      const start = performance.now() + 60
      setPlaying(true)
      const handle: Playback = playSequence(notes, {
        voice,
        alongside,
        onNote: setActiveIndex,
        onStop: () => {
          if (pb.current === handle) reset()
        },
        onEnd,
      })
      pb.current = handle
      const tick = () => {
        setPlayhead(Math.max(0, performance.now() - start))
        raf.current = requestAnimationFrame(tick)
      }
      tick()
    },
    [stop, reset, voice],
  )

  useEffect(() => stop, [stop])
  return { play, stop, playing, playhead, activeIndex }
}
