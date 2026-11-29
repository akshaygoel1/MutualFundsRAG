export const EXAMPLES = [
  'Expense ratio of HDFC Flexi Cap?',
  'What is the ELSS lock-in period?',
  'Minimum SIP for HDFC Mid Cap?',
]

export default function ExamplePrompts({ onPick, disabled }) {
  return (
    <div className="mt-6">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
        Try asking
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        {EXAMPLES.map((question) => (
          <button
            key={question}
            type="button"
            disabled={disabled}
            onClick={() => onPick(question)}
            className="focus-ring rounded-full border border-slate-200 bg-white px-3.5 py-2 text-left text-[13px] text-ink shadow-sm transition hover:border-brand/50 hover:bg-brand/5 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {question}
          </button>
        ))}
      </div>
    </div>
  )
}
