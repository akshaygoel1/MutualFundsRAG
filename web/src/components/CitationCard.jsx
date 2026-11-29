export default function CitationCard({ citation }) {
  if (!citation?.url) return null

  return (
    <a
      href={citation.url}
      target="_blank"
      rel="noopener noreferrer"
      className="focus-ring mt-3 flex items-start gap-3 rounded-xl border border-brand/25 bg-brand/5 p-3 transition hover:border-brand/60 hover:bg-brand/10"
    >
      <span
        className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand/15 text-sm text-brand-dark"
        aria-hidden="true"
      >
        ↗
      </span>
      <span className="min-w-0">
        <span className="block text-[10px] font-semibold uppercase tracking-wide text-brand-dark">
          Source · Groww
        </span>
        <span className="block break-words text-[13px] font-medium text-ink">
          {citation.title || citation.url}
        </span>
        <span className="block break-all text-[11px] text-slate-500">
          {citation.url}
        </span>
      </span>
    </a>
  )
}
