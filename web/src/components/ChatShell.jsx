import { useEffect, useRef, useState } from 'react'
import MessageList from './MessageList.jsx'
import { DISCLAIMER } from '../constants.js'

export default function ChatShell({ messages, loading, error, onSend }) {
  const [draft, setDraft] = useState('')
  const inputRef = useRef(null)

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  const submit = () => {
    const question = draft.trim()
    if (!question || loading) return
    onSend(question)
    setDraft('')
  }

  const onKeyDown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  const setupError = error.toLowerCase().includes('corpus not built')

  return (
    <div className="flex h-[100dvh] min-h-[480px] flex-col bg-canvas">
      <header className="shrink-0 border-b border-slate-200 bg-white px-4 py-3">
        <div className="mx-auto flex w-full max-w-2xl items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand text-[15px] font-bold text-white"
              aria-hidden="true"
            >
              G
            </span>
            <h1 className="truncate text-[15px] font-semibold text-ink sm:text-[16px]">
              Groww · Mutual Fund Facts
            </h1>
          </div>
          <span className="shrink-0 rounded-full bg-brand/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wide text-brand-dark">
            Facts-only
          </span>
        </div>
      </header>

      <MessageList messages={messages} loading={loading} onPick={onSend} />

      <footer className="shrink-0 border-t border-slate-200 bg-white px-4 py-3">
        <div className="mx-auto w-full max-w-2xl">
          {error && (
            <div
              role="alert"
              className="mb-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-[12px] leading-5 text-red-800"
            >
              <p>{error}</p>
              {setupError && (
                <code className="mt-1 block break-all font-mono text-[11px]">
                  python -m pipeline all
                </code>
              )}
            </div>
          )}

          <div className="flex items-end gap-2 rounded-card border border-slate-200 bg-white p-2 shadow-sm focus-within:border-brand/60">
            <textarea
              ref={inputRef}
              rows={1}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
              disabled={loading}
              placeholder="Ask about expense ratio, exit load, lock-in…"
              aria-label="Ask a factual question"
              className="focus-ring max-h-32 min-h-[38px] flex-1 resize-none bg-transparent px-2 py-2 text-[14px] leading-5 text-ink outline-none placeholder:text-slate-400 disabled:opacity-60"
            />
            <button
              type="button"
              onClick={submit}
              disabled={loading || !draft.trim()}
              className="focus-ring flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand text-white transition hover:bg-brand-dark disabled:cursor-not-allowed disabled:opacity-40"
              aria-label="Send question"
            >
              <svg
                viewBox="0 0 24 24"
                className="h-4 w-4"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M5 12h14M13 6l6 6-6 6" />
              </svg>
            </button>
          </div>

          <p className="mt-2 text-center text-[11px] text-slate-500">{DISCLAIMER}</p>
        </div>
      </footer>
    </div>
  )
}
