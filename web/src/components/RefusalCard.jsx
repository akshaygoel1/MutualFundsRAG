import CitationCard from './CitationCard.jsx'
import { formatDate, splitAnswer } from '../format.js'

const BADGES = {
  refusal: 'Facts only',
  pii_block: 'Private data not accepted',
  coverage_gap: 'Not in these pages',
  out_of_scope: 'Outside the source set',
  clarify: 'Please clarify',
}

const TONES = {
  pii_block: 'border-amber-200 bg-amber-50/70',
  coverage_gap: 'border-amber-200 bg-amber-50/50',
  out_of_scope: 'border-amber-200 bg-amber-50/50',
  clarify: 'border-slate-200 bg-slate-50',
  refusal: 'border-amber-200 bg-amber-50/50',
}

export default function RefusalCard({ message }) {
  const badge = BADGES[message.type] || 'Facts only'
  const tone = TONES[message.type] || TONES.refusal
  const body = message.body || splitAnswer(message.answer)

  return (
    <article className={`reveal rounded-card border p-4 shadow-card ${tone}`}>
      <div className="flex items-center gap-2">
        <span
          className="flex h-6 w-6 items-center justify-center rounded-full bg-amber-100 text-xs text-amber-700"
          aria-hidden="true"
        >
          i
        </span>
        <span className="text-[11px] font-semibold uppercase tracking-wide text-amber-800">
          {badge}
        </span>
      </div>

      <p className="mt-2 text-[14px] leading-6 text-ink">{body}</p>

      <CitationCard citation={message.citation} />

      {message.last_updated && (
        <p className="mt-2 text-[11px] text-slate-500">
          Last updated from sources: {formatDate(message.last_updated)}
        </p>
      )}
    </article>
  )
}
