import CitationCard from './CitationCard.jsx'
import { formatDate, splitAnswer } from '../format.js'

export default function AnswerCard({ message }) {
  return (
    <article className="reveal rounded-card border border-slate-200 bg-white p-4 shadow-card">
      <div className="flex items-center gap-2">
        <span
          className="flex h-6 w-6 items-center justify-center rounded-full bg-brand/15 text-[11px] font-bold text-brand-dark"
          aria-hidden="true"
        >
          ✓
        </span>
        <span className="text-[11px] font-semibold uppercase tracking-wide text-brand-dark">
          Answered from Groww
        </span>
      </div>

      <p className="mt-2 text-[14px] leading-6 text-ink">{splitAnswer(message.answer)}</p>

      <CitationCard citation={message.citation} />

      {message.last_updated && (
        <p className="mt-2 text-[11px] text-slate-500">
          Last updated from sources: {formatDate(message.last_updated)}
        </p>
      )}
    </article>
  )
}
