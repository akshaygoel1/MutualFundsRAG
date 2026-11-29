import AnswerCard from './AnswerCard.jsx'
import RefusalCard from './RefusalCard.jsx'
import ExamplePrompts from './ExamplePrompts.jsx'
import { redactForDisplay } from '../format.js'

const SAFE_TYPES = new Set([
  'refusal',
  'pii_block',
  'coverage_gap',
  'out_of_scope',
  'clarify',
])

function LoadingBubble() {
  return (
    <div className="reveal flex justify-start">
      <div className="rounded-card border border-slate-200 bg-white px-4 py-3 shadow-card">
        <div className="flex items-center gap-1.5" aria-label="Loading answer">
          {[0, 1, 2].map((index) => (
            <span
              key={index}
              className="sender-dot h-1.5 w-1.5 rounded-full bg-brand"
              style={{ animationDelay: `${index * 140}ms` }}
            />
          ))}
        </div>
      </div>
    </div>
  )
}

export default function MessageList({ messages, loading, onPick }) {
  return (
    <div className="scrollbar-thin flex-1 overflow-y-auto px-4 py-6">
      <div className="mx-auto w-full max-w-2xl space-y-4">
        {messages.length === 0 && !loading && (
          <div className="reveal rounded-card border border-slate-200 bg-white p-5 shadow-card sm:p-6">
            <h2 className="text-[16px] font-semibold leading-6 text-ink sm:text-[18px]">
              Ask a factual question about HDFC Mutual Fund schemes. Answers come
              only from official Groww pages.
            </h2>
            <p className="mt-2 text-[13px] leading-5 text-slate-500">
              No advice, no performance claims — just sourced facts.
            </p>
            <ExamplePrompts onPick={onPick} disabled={loading} />
          </div>
        )}

        {messages.map((message) => (
          <div key={message.id}>
            {message.role === 'user' ? (
              <div className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-brand/10 px-4 py-2.5 text-[14px] leading-6 text-ink ring-1 ring-brand/15">
                  {redactForDisplay(message.question)}
                </div>
              </div>
            ) : SAFE_TYPES.has(message.type) ? (
              <RefusalCard message={message} />
            ) : (
              <AnswerCard message={message} />
            )}
          </div>
        ))}

        {loading && <LoadingBubble />}
      </div>
    </div>
  )
}
