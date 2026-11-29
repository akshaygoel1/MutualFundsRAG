import { useEffect, useState } from 'react'
import CitationCard from './CitationCard.jsx'
import TracePanel from './TracePanel.jsx'
import { formatDate, splitAnswer } from '../format.js'

export default function AnswerCard({ message }) {
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open])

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

      {message.trace && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((value) => !value)}
            className="focus-ring flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-[12px] font-medium text-slate-600 transition hover:bg-slate-50"
          >
            <span>How this answer was built</span>
            <span aria-hidden="true" className="text-slate-400">
              {open ? '−' : '+'}
            </span>
          </button>
          {open && <TracePanel trace={message.trace} />}
        </div>
      )}
    </article>
  )
}
