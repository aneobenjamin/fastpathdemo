import type { NoteEvent } from './notes'

export type Mode = 'full' | 'notes'

export type Facts = {
  noteCount: number
  durationSeconds: number
  notesPerSecond: number
  uniqueNotes: number
  favoriteNotes: string[]
  register: string
  ascendingRatio: number
  rhythmRegularity: number
  longestPauseSeconds: number
  tags: string[]
}

export type Performance = {
  id: string
  name: string
  isBot: boolean
  isGenerated?: boolean
  archetype?: string | null
  durationMs: number
  noteCount: number
  createdAt: string
  profileTitle?: string | null
  profileText?: string | null
  profileTitle_en?: string | null
  profileText_en?: string | null
  name_en?: string | null
  generatedText?: string | null
  generatedText_en?: string | null
  originality?: number | null
  x_full?: number | null
  y_full?: number | null
  x_notes?: number | null
  y_notes?: number | null
  tribe_full?: string | null
  tribe_notes?: string | null
  notes: NoteEvent[]
  facts: Facts
  emb_full?: number[] | null
}

export type Tribe = {
  id: string
  mode: Mode
  index: number
  name: string
  description: string
  name_en?: string | null
  description_en?: string | null
  size: number
  facts: {
    size: number
    avgNotesPerSecond: number
    avgNoteCount: number
    commonTags: string[]
    favoriteNotes: string[]
  }
}

export type Similar = {
  source: string
  target: string
  mode: Mode
  rank: number
  cosine: number
  euclidean: number
  score: number
  explanation?: string | null
  explanation_en?: string | null
}

export type JobStep = { id: string; label: string }

export type Job = {
  status: 'idle' | 'running' | 'done' | 'error'
  step: string | null
  done?: string[]
  steps: JobStep[]
  /** The engine that computed this run: 'numpy' is the simulation, 'aga' is the Neo4j FastPath. */
  backend?: 'aga' | 'local' | 'numpy'
  /** True whenever the vectors do not come from the Neo4j FastPath. */
  simulated?: boolean
  error?: string
  elapsedSeconds?: number
  people?: number
  total?: number
  llm?: boolean
  /** True when this Event used up its language-model calls and the texts are the rule-based ones. */
  llmLimited?: boolean
}

export type StageState = {
  /** 'open' | 'closed'. A closed Event takes no new Performances until the Presenter reopens it. */
  eventStatus: string | null
  performances: Performance[]
  tribes: Tribe[]
  similar: Similar[]
  job: Job
  hasResults: boolean
}

export type Health = {
  neo4j: boolean
  backend: string
  agaConfigured: boolean
  llm: boolean
  model: string | null
  fastpath?: Record<string, number>
}

/** The Event's own AGA session: idle | starting | ready | error. `error` is an `i18n:` key. */
export type AgaSession = {
  status: string
  error: string | null
  active: number
  limit: number
  ttlMinutes: number
}

export type Lobby = {
  count: number
  bots: number
  totalNotes: number
  recent: { id: string; name: string; noteCount: number; createdAt: string }[]
}

export type Composition = {
  performanceId: string
  title: string
  text: string
  title_en?: string | null
  text_en?: string | null
  generatedBy: 'llm' | 'template'
  notes: NoteEvent[]
  targetTribe: string
  landedTribe: string
  landedInTarget: boolean
  x: number
  y: number
  neighbors: Similar[]
  llmLimited?: boolean
}

export type Verdict = {
  level: 'very' | 'similar' | 'weak' | 'different'
  label: string
  similar: boolean
  thresholds: { very: number; similar: number; weak: number }
  reference: { knnMedian?: number; bestNeighbourMedian?: number; pairs?: number }
}

export type AskResult = {
  question: string
  queryId: string
  params: Record<string, string | boolean>
  cypher: string
  rows: Record<string, unknown>[]
  answer: string
  llmLimited?: boolean
}

export type Explanation = {
  text: string
  scores: { cosine: number; euclidean: number; score: number }
  verdict: Verdict
  cached: boolean
  llmLimited?: boolean
}

/** What a Participant sees about their own Performance. */
export type MyResult = {
  profileTitle: string | null
  profileText: string | null
  profileTitle_en: string | null
  profileText_en: string | null
  originality: number | null
  tribeName: string | null
  tribeDescription: string | null
  tribeName_en: string | null
  tribeDescription_en: string | null
  tribeId: string | null
  soulmate: string | null
  soulmateIsBot: boolean | null
  soulmateNotes?: NoteEvent[]
  score: number | null
  notesPerSecond: number | null
}
