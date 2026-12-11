import { AnimatePresence, motion } from 'framer-motion'
import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useI18n, type Lang } from '../../../lib/i18n'

type Mapping = { from: string; to: string }
type Use = { color: string; title: string; text: string; data: string; gaps: number[]; events: Partial<Record<number, string>> }
type Dataset = { name: string; url: string; events: string; question: string }
// What the Person, Note, Time and Tribe of the demo are in this domain, why it pays off, and where to try it.
type Detail = { person: string; note: string; time: string; tribe: string; value: string; datasets: Dataset[] }

const MAPPING: Record<Lang, Mapping[]> = {
  pt: [
    { from: 'Pessoa', to: 'Cliente, aluno, paciente, máquina' },
    { from: 'Nota', to: 'Evento: compra, login, entrega, alarme' },
    { from: 'Tempo', to: 'Quando aconteceu, relativo a hoje' },
    { from: 'Tribo', to: 'Segmento comportamental' },
  ],
  en: [
    { from: 'Person', to: 'Customer, student, patient, machine' },
    { from: 'Note', to: 'Event: purchase, login, assignment, alarm' },
    { from: 'Time', to: 'When it happened, relative to today' },
    { from: 'Tribe', to: 'Behavioural segment' },
  ],
}

const USES: Record<Lang, Use[]> = {
  pt: [
    { color: '#2EC4FF', title: 'Jornada do cliente', text: 'Encontrar clientes com a mesma trajetória de navegação, compra e atendimento para prever conversão ou churn.', data: 'Olist, REES46 eCommerce, Retailrocket', gaps: [0, 0.07, 0.24, 0.3, 0.62, 0.9], events: { 0: 'visita', 2: 'carrinho', 4: 'cupom', 5: 'compra' } },
    { color: '#FF3D71', title: 'Fraude e risco', text: 'Três logins falhos em 5 segundos não é o mesmo que em um mês. Vetores capturam o ritmo da fraude.', data: 'PaySim, IBM Credit Card Transactions', gaps: [0, 0.04, 0.08, 0.12, 0.85, 0.89], events: { 0: '3 falhas em 5s', 4: 'saque' } },
    { color: '#3DDC97', title: 'Saúde', text: 'Pacientes com históricos parecidos de consultas, exames e internações, para coortes e próximos passos.', data: 'Synthea, MIMIC-IV Demo', gaps: [0, 0.3, 0.38, 0.7, 0.95], events: { 0: 'consulta', 1: 'exames', 3: 'internação', 4: 'alta' } },
    { color: '#FF8A3D', title: 'Educação', text: 'A jornada do aluno (acessos, trabalhos, provas) mostra quem segue o caminho de quem desistiu, a tempo de a tutoria orientar.', data: 'OULAD (Open University)', gaps: [0, 0.12, 0.24, 0.42, 0.55, 0.95], events: { 0: 'matrícula', 2: 'aulas', 3: 'trabalho', 5: 'evasão' } },
    { color: '#FFD23F', title: 'Manutenção preditiva', text: 'Sequências de alarmes e leituras de sensores que antecedem falhas em equipamentos.', data: 'NASA C-MAPSS', gaps: [0, 0.25, 0.5, 0.68, 0.8, 0.88, 0.94], events: { 0: 'vibração', 2: 'calor', 3: 'alarmes', 6: 'falha' } },
    { color: '#9B5CFF', title: 'Próxima melhor ação', text: 'Compara a jornada de um cliente de crédito com as que viraram empréstimo, olhando só o que veio antes do fechamento, e sugere ao vendedor o próximo passo.', data: 'BPI Challenge 2017', gaps: [0, 0.16, 0.34, 0.54, 0.8], events: { 0: 'contato', 1: 'ligação', 2: 'simulação', 3: 'próxima ação?', 4: 'empréstimo' } },
    { color: '#FF4FD8', title: 'Conteúdo e streaming', text: 'Usuários que consomem na mesma ordem e no mesmo ritmo, para recomendação e retenção.', data: 'KKBox Churn, Last.fm 1K', gaps: [0, 0.08, 0.16, 0.42, 0.5, 0.58, 0.84, 0.92], events: { 0: 'maratona', 3: 'maratona', 6: 'maratona' } },
  ],
  en: [
    { color: '#2EC4FF', title: 'Customer journey', text: 'Find customers with the same browsing, purchase and support path to predict conversion or churn.', data: 'Olist, REES46 eCommerce, Retailrocket', gaps: [0, 0.07, 0.24, 0.3, 0.62, 0.9], events: { 0: 'visit', 2: 'cart', 4: 'coupon', 5: 'purchase' } },
    { color: '#FF3D71', title: 'Fraud and risk', text: 'Three failed logins in 5 seconds is not the same as in a month. Vectors capture the rhythm of fraud.', data: 'PaySim, IBM Credit Card Transactions', gaps: [0, 0.04, 0.08, 0.12, 0.85, 0.89], events: { 0: '3 failures in 5s', 4: 'withdrawal' } },
    { color: '#3DDC97', title: 'Healthcare', text: 'Patients with similar histories of visits, tests and admissions, for cohorts and next steps.', data: 'Synthea, MIMIC-IV Demo', gaps: [0, 0.3, 0.38, 0.7, 0.95], events: { 0: 'visit', 1: 'tests', 3: 'admission', 4: 'discharge' } },
    { color: '#FF8A3D', title: 'Education', text: 'A student\'s journey (logins, assignments, exams) shows who is on the path of those who dropped out, in time to step in.', data: 'OULAD (Open University)', gaps: [0, 0.12, 0.24, 0.42, 0.55, 0.95], events: { 0: 'enrolment', 2: 'classes', 3: 'assignment', 5: 'dropout' } },
    { color: '#FFD23F', title: 'Predictive maintenance', text: 'Sequences of alarms and sensor readings that come before equipment failures.', data: 'NASA C-MAPSS', gaps: [0, 0.25, 0.5, 0.68, 0.8, 0.88, 0.94], events: { 0: 'vibration', 2: 'heat', 3: 'alarms', 6: 'failure' } },
    { color: '#9B5CFF', title: 'Next best action', text: 'Compares a borrower\'s journey with the ones that became a loan, looking only at what came before closing, and suggests the loan officer\'s next step.', data: 'BPI Challenge 2017', gaps: [0, 0.16, 0.34, 0.54, 0.8], events: { 0: 'lead', 1: 'call', 2: 'quote', 3: 'next action?', 4: 'loan' } },
    { color: '#FF4FD8', title: 'Content and streaming', text: 'Users who consume in the same order and at the same pace, for recommendation and retention.', data: 'KKBox Churn, Last.fm 1K', gaps: [0, 0.08, 0.16, 0.42, 0.5, 0.58, 0.84, 0.92], events: { 0: 'binge', 3: 'binge', 6: 'binge' } },
  ],
}

const LINK = {
  olist: 'https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce',
  rees46: 'https://www.kaggle.com/datasets/mkechinov/ecommerce-behavior-data-from-multi-category-store',
  retailrocket: 'https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset',
  onlineRetail: 'https://archive.ics.uci.edu/dataset/502/online+retail+ii',
  instacart: 'https://www.kaggle.com/datasets/psparks/instacart-market-basket-analysis',
  paysim: 'https://www.kaggle.com/datasets/ealaxi/paysim1',
  ibm: 'https://www.kaggle.com/datasets/ealtman2019/credit-card-transactions',
  synthea: 'https://synthea.mitre.org/downloads',
  mimic: 'https://physionet.org/content/mimic-iv-demo/',
  oulad: 'https://archive.ics.uci.edu/dataset/349/open+university+learning+analytics+dataset',
  cmapss: 'https://www.kaggle.com/datasets/behrad3d/nasa-cmaps',
  bpi: 'https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884',
  kkbox: 'https://www.kaggle.com/c/kkbox-churn-prediction-challenge',
  lastfm: 'http://ocelma.net/MusicRecommendationDataset/lastfm-1K.html',
}

// Same order as USES. Datasets, events and questions come from docs/aplicacoes.md.
const DETAILS: Record<Lang, Detail[]> = {
  pt: [
    {
      person: 'Cliente, sessão ou visitante', note: 'Visita, carrinho, pedido, pagamento, entrega, avaliação', time: 'Quando cada evento aconteceu, até a data de corte', tribe: 'Jornadas de compra parecidas',
      value: 'Antecipa conversão e churn olhando para quem já fez o mesmo caminho, no mesmo ritmo, e recomenda a partir dessas pessoas.',
      datasets: [
        { name: 'Olist Brazilian E-Commerce', url: LINK.olist, events: 'Pedido, pagamento, entrega, avaliação', question: 'Quais jornadas de compra terminam em avaliação ruim?' },
        { name: 'REES46 eCommerce Behavior', url: LINK.rees46, events: 'view, cart, remove_from_cart, purchase', question: 'Quais sessões se parecem com as que convertem?' },
        { name: 'Retailrocket', url: LINK.retailrocket, events: 'view, addtocart, transaction', question: 'Recomendação por usuários com o mesmo ritmo de navegação' },
        { name: 'Online Retail II (UCI)', url: LINK.onlineRetail, events: 'Compra por categoria de produto', question: 'Segmentação RFM baseada em sequência' },
        { name: 'Instacart Market Basket', url: LINK.instacart, events: 'Pedido por corredor ou departamento', question: 'Prever a próxima recompra' },
      ],
    },
    {
      person: 'Conta ou cartão', note: 'Transferência, saque, pagamento, tipo de estabelecimento, erro', time: 'Minutos a horas entre transações', tribe: 'Padrões de uso; um deles é o das fraudes conhecidas',
      value: 'Acha contas que repetem o ritmo de fraudes já confirmadas, mesmo quando cada transação, sozinha, parece normal.',
      datasets: [
        { name: 'PaySim', url: LINK.paysim, events: 'CASH_IN, CASH_OUT, TRANSFER, PAYMENT, DEBIT por hora', question: 'Contas com o mesmo padrão "transferência seguida de saque" das fraudes conhecidas' },
        { name: 'IBM Credit Card Transactions', url: LINK.ibm, events: 'Tipo de estabelecimento (MCC), tipo de transação, erros', question: 'Mudança brusca de ritmo de uso antes da fraude' },
      ],
    },
    {
      person: 'Paciente ou internação', note: 'Consulta, condição, exame, prescrição, transferência', time: 'Dias entre os eventos clínicos', tribe: 'Coortes com a mesma trajetória clínica',
      value: 'Forma coortes pela trajetória, não só pelo diagnóstico, e mostra pacientes parecidos para apoiar o próximo passo do cuidado.',
      datasets: [
        { name: 'Synthea (sintético)', url: LINK.synthea, events: 'Consultas, condições, procedimentos, medicações', question: 'Coortes de pacientes com a mesma trajetória clínica' },
        { name: 'MIMIC-IV Clinical Database Demo', url: LINK.mimic, events: 'Exames, prescrições, transferências entre unidades', question: 'Pacientes parecidos para apoiar o próximo passo de cuidado' },
      ],
    },
    {
      person: 'Aluno numa disciplina (a matrícula)', note: 'Acesso ao material (aula, fórum, quiz), entrega de trabalho, nota, prova', time: 'Dias desde o início da turma, até o dia da decisão', tribe: 'Jornadas de estudo parecidas; uma delas é a de quem desiste',
      value: 'Avisa a tutoria quem está repetindo o caminho de quem desistiu (sumiço nas primeiras semanas, trabalho não entregue, queda de acessos) enquanto ainda dá para orientar o aluno e evitar a evasão.',
      datasets: [
        { name: 'OULAD (Open University Learning Analytics)', url: LINK.oulad, events: 'Cliques diários por tipo de material, entregas de trabalhos com nota, resultado final', question: 'Quais alunos, no dia da decisão, já repetem a jornada de quem desistiu? Para quem a tutoria liga esta semana?' },
      ],
    },
    {
      person: 'Motor ou equipamento', note: 'Leitura de sensor em faixas (ex.: "temperatura alta"), alarme', time: 'Ciclos de operação', tribe: 'Escaladas de sinais parecidas',
      value: 'Avisa antes da falha quando um equipamento repete a escalada de sinais de outros que já falharam.',
      datasets: [
        { name: 'NASA C-MAPSS Turbofan', url: LINK.cmapss, events: 'Leituras de sensores discretizadas em faixas', question: 'Motores com a mesma escalada de sinais antes da falha' },
      ],
    },
    {
      person: 'Cliente em negociação de crédito (o lead)', note: 'Contato do vendedor (ligação, e-mail), simulação, documentos, proposta', time: 'Horas ou dias entre os contatos, até o fechamento (ou até hoje, na jornada em andamento)', tribe: 'Jornadas de sucesso parecidas, cortadas antes do fechamento',
      value: 'Agrupa as jornadas que viraram empréstimo pelo que aconteceu antes do fechamento. Quando a jornada de hoje se parece com um desses grupos, o vendedor vê a próxima melhor ação: o passo que, nas jornadas parecidas, veio a seguir e levou à venda.',
      datasets: [
        { name: 'BPI Challenge 2017', url: LINK.bpi, events: 'Pedidos de empréstimo de um banco: A_Create, O_Offer, W_Call after offers, O_Accepted…', question: 'Com quais pedidos aceitos, cortados antes do aceite, o pedido em andamento se parece? Que atividade veio a seguir neles?' },
      ],
    },
    {
      person: 'Assinante ou usuário', note: 'Transação de assinatura, escuta por artista ou gênero', time: 'Dias de uso', tribe: 'Hábitos de consumo',
      value: 'Encontra assinantes com o padrão de uso de quem cancelou e recomenda a partir de quem consome na mesma ordem e ritmo.',
      datasets: [
        { name: 'KKBox Churn Prediction', url: LINK.kkbox, events: 'Transações de assinatura e logs diários de escuta', question: 'Assinantes com o padrão de uso de quem cancelou' },
        { name: 'Last.fm 1K', url: LINK.lastfm, events: 'Scrobbles por artista ou gênero', question: 'Usuários que escutam na mesma ordem e no mesmo ritmo' },
      ],
    },
  ],
  en: [
    {
      person: 'Customer, session or visitor', note: 'Visit, cart, order, payment, delivery, review', time: 'When each event happened, up to the cut-off date', tribe: 'Similar purchase journeys',
      value: 'Anticipates conversion and churn by looking at those who already took the same path, at the same pace, and recommends from them.',
      datasets: [
        { name: 'Olist Brazilian E-Commerce', url: LINK.olist, events: 'Order, payment, delivery, review', question: 'Which purchase journeys end in a bad review?' },
        { name: 'REES46 eCommerce Behavior', url: LINK.rees46, events: 'view, cart, remove_from_cart, purchase', question: 'Which sessions look like the ones that convert?' },
        { name: 'Retailrocket', url: LINK.retailrocket, events: 'view, addtocart, transaction', question: 'Recommendations from users with the same browsing pace' },
        { name: 'Online Retail II (UCI)', url: LINK.onlineRetail, events: 'Purchase by product category', question: 'Sequence-based RFM segmentation' },
        { name: 'Instacart Market Basket', url: LINK.instacart, events: 'Order by aisle or department', question: 'Predict the next reorder' },
      ],
    },
    {
      person: 'Account or card', note: 'Transfer, withdrawal, payment, merchant type, error', time: 'Minutes to hours between transactions', tribe: 'Usage patterns; one of them is that of known fraud',
      value: 'Finds accounts that repeat the rhythm of confirmed fraud, even when each transaction looks normal on its own.',
      datasets: [
        { name: 'PaySim', url: LINK.paysim, events: 'CASH_IN, CASH_OUT, TRANSFER, PAYMENT, DEBIT per hour', question: 'Accounts with the same "transfer then cash out" pattern as known fraud' },
        { name: 'IBM Credit Card Transactions', url: LINK.ibm, events: 'Merchant type (MCC), transaction type, errors', question: 'A sudden change in usage rhythm before fraud' },
      ],
    },
    {
      person: 'Patient or admission', note: 'Visit, condition, test, prescription, transfer', time: 'Days between clinical events', tribe: 'Cohorts with the same clinical path',
      value: 'Builds cohorts by path, not only by diagnosis, and shows similar patients to support the next step of care.',
      datasets: [
        { name: 'Synthea (synthetic)', url: LINK.synthea, events: 'Visits, conditions, procedures, medications', question: 'Patient cohorts with the same clinical path' },
        { name: 'MIMIC-IV Clinical Database Demo', url: LINK.mimic, events: 'Tests, prescriptions, transfers between units', question: 'Similar patients to support the next step of care' },
      ],
    },
    {
      person: 'Student in a module (the registration)', note: 'Access to material (lesson, forum, quiz), assignment submission, score, exam', time: 'Days since the course started, up to the decision day', tribe: 'Similar study journeys; one of them is that of students who drop out',
      value: 'Tells advisors which students are repeating the path of those who dropped out (gone quiet in the first weeks, a missed assignment, falling activity) while there is still time to guide them and prevent the dropout.',
      datasets: [
        { name: 'OULAD (Open University Learning Analytics)', url: LINK.oulad, events: 'Daily clicks by type of material, assignment submissions with scores, final result', question: 'Which students, on the decision day, already repeat the journey of those who dropped out? Who should advisors call this week?' },
      ],
    },
    {
      person: 'Engine or equipment', note: 'Sensor reading in bands (e.g. "high temperature"), alarm', time: 'Operating cycles', tribe: 'Similar signal escalations',
      value: 'Warns before the failure when a machine repeats the signal escalation of others that already failed.',
      datasets: [
        { name: 'NASA C-MAPSS Turbofan', url: LINK.cmapss, events: 'Sensor readings discretised into bands', question: 'Engines with the same signal escalation before failure' },
      ],
    },
    {
      person: 'Borrower in a loan conversation (the lead)', note: 'Loan officer contact (call, email), quote, documents, offer', time: 'Hours or days between contacts, up to closing (or up to today, for a journey in progress)', tribe: 'Similar successful journeys, cut before closing',
      value: 'Groups the journeys that became a loan by what happened before closing. When today\'s journey looks like one of those groups, the loan officer sees the next best action: the step that came next in similar journeys and led to the sale.',
      datasets: [
        { name: 'BPI Challenge 2017', url: LINK.bpi, events: 'A bank\'s loan applications: A_Create, O_Offer, W_Call after offers, O_Accepted…', question: 'Which accepted applications, cut before acceptance, does the open one look like? Which activity came next in them?' },
      ],
    },
    {
      person: 'Subscriber or user', note: 'Subscription transaction, listen by artist or genre', time: 'Days of use', tribe: 'Consumption habits',
      value: 'Finds subscribers with the usage pattern of those who cancelled, and recommends from those who consume in the same order and pace.',
      datasets: [
        { name: 'KKBox Churn Prediction', url: LINK.kkbox, events: 'Subscription transactions and daily listening logs', question: 'Subscribers with the usage pattern of those who cancelled' },
        { name: 'Last.fm 1K', url: LINK.lastfm, events: 'Scrobbles by artist or genre', question: 'Users who listen in the same order and at the same pace' },
      ],
    },
  ],
}

function EventTrail({ color, gaps, events, delay }: { color: string; gaps: number[]; events: Partial<Record<number, string>>; delay: number }) {
  return (
    <div className="relative mt-2 h-14">
      <div className="absolute left-0 right-0 top-5 h-px" style={{ background: `linear-gradient(90deg, ${color}66, transparent)` }} />
      {gaps.map((g, i) => (
        <motion.div
          key={i}
          className="absolute top-5 -translate-x-1/2 -translate-y-1/2"
          style={{ left: `${4 + g * 90}%` }}
          initial={{ scale: 0, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ delay: delay + i * 0.08, type: 'spring', stiffness: 300 }}
        >
          <span className="block h-3.5 w-3.5 rounded-full" style={{ background: color, boxShadow: `0 0 14px ${color}` }} />
          {events[i] && <span className="absolute left-0 top-5 whitespace-nowrap font-mono text-[10px] text-white/45">{events[i]}</span>}
        </motion.div>
      ))}
    </div>
  )
}

function UseDetail({ index, onClose }: { index: number; onClose: () => void }) {
  const { t, lang } = useI18n()
  const use = USES[lang][index]
  const detail = DETAILS[lang][index]
  const roles = [detail.person, detail.note, detail.time, detail.tribe]

  useEffect(() => {
    // Capture phase, so the Stage's own key handler never sees these: arrows and digits would change the act.
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'Escape' || e.key.startsWith('Arrow') || /^[0-9]$/.test(e.key)) e.stopPropagation()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [onClose])

  // A portal: the act sits in an animated (transformed) container, which would trap a fixed overlay inside it.
  return createPortal(
    <motion.div className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 p-10 backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose}>
      <motion.section
        role="dialog"
        aria-modal="true"
        aria-label={use.title}
        initial={{ y: 40, scale: 0.97 }}
        animate={{ y: 0, scale: 1 }}
        exit={{ y: 40, scale: 0.97 }}
        transition={{ type: 'spring', stiffness: 300, damping: 30 }}
        onClick={(e) => e.stopPropagation()}
        className="relative flex max-h-full w-full max-w-6xl flex-col gap-6 overflow-y-auto rounded-[32px] bg-[#0b0a14] p-10"
        style={{ boxShadow: `inset 0 0 0 1px ${use.color}55, 0 0 80px ${use.color}22` }}
      >
        <div className="flex items-start justify-between gap-6">
          <div>
            <h3 className="font-display text-5xl font-bold" style={{ color: use.color }}>{use.title}</h3>
            <p className="mt-3 max-w-4xl text-xl leading-relaxed text-white/75">{use.text}</p>
          </div>
          <button onClick={onClose} className="shrink-0 rounded-full px-4 py-2 font-mono text-sm text-white/50 ring-1 ring-white/15 hover:text-white">{t('apps.close')}</button>
        </div>

        <div>
          <p className="font-mono text-xs uppercase tracking-[0.3em] text-mute">{t('apps.inThisDomain')}</p>
          <div className="mt-3 grid grid-cols-4 gap-3">
            {MAPPING[lang].map((m, i) => (
              <div key={m.from} className="rounded-2xl px-4 py-3" style={{ background: `${use.color}14`, boxShadow: `inset 0 0 0 1px ${use.color}33` }}>
                <p className="font-display text-lg font-bold">{m.from}</p>
                <p className="text-base text-white/70">{roles[i]}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-2xl px-5 py-4" style={{ background: `${use.color}1f` }}>
          <p className="font-mono text-xs uppercase tracking-[0.3em] text-mute">{t('apps.value')}</p>
          <p className="mt-1 text-xl leading-relaxed">{detail.value}</p>
        </div>

        <div>
          <p className="font-mono text-xs uppercase tracking-[0.3em] text-mute">{t('apps.datasets')}</p>
          <div className="mt-3 flex flex-col gap-2">
            {detail.datasets.map((d) => (
              <div key={d.name} className="grid grid-cols-[1.1fr_1.3fr_1.6fr] gap-4 rounded-xl px-4 py-3 ring-1 ring-white/10">
                <a href={d.url} target="_blank" rel="noreferrer" className="font-semibold underline decoration-white/30 underline-offset-4 hover:decoration-white" style={{ color: use.color }}>{d.name}</a>
                <p className="text-sm text-white/60"><span className="font-mono text-[10px] uppercase tracking-wider text-white/35">{t('apps.events')} </span>{d.events}</p>
                <p className="text-sm text-white/80"><span className="font-mono text-[10px] uppercase tracking-wider text-white/35">{t('apps.question')} </span>{d.question}</p>
              </div>
            ))}
          </div>
        </div>
      </motion.section>
    </motion.div>,
    document.body,
  )
}

export function Applications() {
  const { t, lang } = useI18n()
  const [open, setOpen] = useState<number | null>(null)
  const close = useCallback(() => setOpen(null), [])
  return (
    <div className="flex h-full flex-col gap-8 px-14 pb-10">
      <div className="flex items-end justify-between gap-10">
        <div>
          <p className="font-mono text-sm uppercase tracking-[0.35em] text-mute">{t('apps.kicker')}</p>
          <h2 className="mt-2 font-display text-6xl font-bold tracking-tight">
            {t('apps.titleA')} <span className="text-gradient">{t('apps.titleB')}</span> {t('apps.titleC')}
          </h2>
        </div>
        <div className="grid grid-cols-4 gap-3">
          {MAPPING[lang].map((m, i) => (
            <motion.div key={i} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 * i }} className="glass w-52 rounded-2xl px-4 py-3">
              <p className="font-display text-lg font-bold">{m.from}</p>
              <p className="text-sm text-white/55">{m.to}</p>
            </motion.div>
          ))}
        </div>
      </div>
      <div className="grid flex-1 grid-cols-4 grid-rows-2 gap-5">
        {USES[lang].map((u, i) => (
          <motion.button
            type="button"
            key={i}
            onClick={() => setOpen(i)}
            initial={{ opacity: 0, y: 30 }}
            animate={{ opacity: 1, y: 0 }}
            whileHover={{ y: -4 }}
            transition={{ delay: 0.3 + i * 0.1 }}
            className="group relative flex flex-col gap-3 overflow-hidden rounded-[28px] p-7 text-left"
            style={{ background: `linear-gradient(150deg, ${u.color}22, rgba(255,255,255,.02) 60%)`, boxShadow: `inset 0 0 0 1px ${u.color}40` }}
          >
            <span className="absolute -right-10 -top-10 h-40 w-40 rounded-full opacity-30 blur-3xl" style={{ background: u.color }} />
            <h3 className="font-display text-3xl font-bold" style={{ color: u.color }}>{u.title}</h3>
            <p className="text-lg leading-relaxed text-white/75">{u.text}</p>
            <EventTrail color={u.color} gaps={u.gaps} events={u.events} delay={0.6 + i * 0.1} />
            <div className="mt-auto flex items-end justify-between gap-4">
              <p className="font-mono text-xs uppercase tracking-wider text-white/40">{t('apps.dataset', { data: u.data })}</p>
              <p className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-white/30 group-hover:text-white/70">{t('apps.open')} →</p>
            </div>
          </motion.button>
        ))}
      </div>
      <AnimatePresence>{open !== null && <UseDetail index={open} onClose={close} />}</AnimatePresence>
    </div>
  )
}
