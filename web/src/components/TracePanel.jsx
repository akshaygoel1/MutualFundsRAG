const STAGES = [
  ['loading', 'Loading'],
  ['chunking', 'Chunking'],
  ['embedding', 'Embedding'],
  ['retrieval', 'Retrieval'],
  ['generation', 'Generation'],
]

const LABELS = {
  snapshot: 'snapshot',
  crawled_at: 'crawled at',
  chunk_ids: 'chunk ids',
  chosen_chunk_id: 'chosen chunk',
  model: 'model',
  dim: 'dimensions',
  k: 'k',
  hits: 'hits',
  scheme: 'scheme',
  fact_type: 'fact type',
  ambiguous: 'ambiguous',
  coverage_gap: 'coverage gap',
  validation: 'validation',
  final_validation: 'final validation',
  attempts: 'attempts',
  status: 'status',
  reason: 'reason',
  latency_ms: 'latency (ms)',
}

function StageValue({ name, value }) {
  if (value === null || value === undefined || value === '') return null
  const label = LABELS[name] || name.replaceAll('_', ' ')

  if (Array.isArray(value)) {
    if (value.length === 0) return null
    return (
      <div className="mt-1">
        <span className="text-[11px] text-slate-500">{label}:</span>
        <ul className="ml-3 list-disc space-y-0.5">
          {value.map((item, index) => (
            <li
              key={index}
              className="break-all font-mono text-[11px] leading-4 text-slate-700"
            >
              {typeof item === 'object' && item !== null
                ? Object.entries(item)
                    .map(([key, val]) => `${key}: ${val}`)
                    .join(' · ')
                : String(item)}
            </li>
          ))}
        </ul>
      </div>
    )
  }

  return (
    <div className="mt-0.5">
      <span className="text-[11px] text-slate-500">{label}:</span>{' '}
      <span className="break-all font-mono text-[11px] text-slate-700">
        {typeof value === 'object' ? JSON.stringify(value) : String(value)}
      </span>
    </div>
  )
}

export default function TracePanel({ trace }) {
  const stages = trace?.stages || {}

  return (
    <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50/80 p-3">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        RAG stages
      </p>
      <ol className="mt-2 space-y-2">
        {STAGES.map(([key, title], index) => (
          <li key={key} className="relative pl-6">
            {index < STAGES.length - 1 && (
              <span
                className="absolute left-[5px] top-3 h-full w-px bg-slate-200"
                aria-hidden="true"
              />
            )}
            <span
              className="absolute left-0 top-1 h-[11px] w-[11px] rounded-full border-2 border-white bg-brand shadow-sm"
              aria-hidden="true"
            />
            <div className="rounded-lg bg-white px-2.5 py-1.5 ring-1 ring-slate-200/70">
              <p className="text-[12px] font-semibold text-ink">{title}</p>
              {Object.entries(stages[key] || {}).map(([name, value]) => (
                <StageValue key={name} name={name} value={value} />
              ))}
              {!stages[key] && (
                <p className="mt-0.5 text-[11px] text-slate-400">No data</p>
              )}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
