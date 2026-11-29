# Five-minute demo script

Facts-only RAG assistant for HDFC Mutual Fund schemes listed on Groww.
Every answer comes from exactly five public Groww pages, cites one URL and never
gives advice.

## Before you start (60 s setup)

```powershell
# Terminal 1 — build the corpus once (P1 -> P3)
python -m pipeline all

# Terminal 2 — API
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 3 — UI
cd web
npm.cmd install
npm.cmd run dev
```

Open <http://127.0.0.1:5173>. Confirm the header shows
**Groww · Mutual Fund Facts** and the **Facts-only** badge.

> No `GROQ_API_KEY`? Nothing breaks. Generation uses deterministic templates
> built from `data/facts.json`; the trace shows
> `model: deterministic-template` and `validation: fallback_template`. With a
> key in `.env`, the same questions use `GROQ_MODEL` and validation passes
> directly.

---

## 0:00–0:45 — Architecture slide (say this)

> "Four explicit stages, each independently runnable from the CLI.
> **Loading** snapshots only the five approved Groww URLs. **Chunking** is
> heading-aware with stable IDs. **Embedding** writes L2-normalized MiniLM
> vectors plus a labeled-fact side channel to ChromaDB. **Retrieval** filters
> by scheme and fact type. **Generation** is grounded, validated and cited.
> Guardrails run *before* everything: PII, intent, router ambiguity, coverage,
> then the model."

Point at the docs: [architecture.md](../architecture.md) ·
[implementation.md](../implementation.md) · [PRD.md](../PRD.md).

## 0:45–1:45 — Live factual question

Click the chip **“Expense ratio of HDFC Flexi Cap?”**

Expected card:

> The expense ratio of HDFC Flexi Cap Fund - Direct Plan Growth is **0.74%** as
> listed on Groww.
> 🔗 HDFC Flexi Cap Fund - Direct Plan Growth – Groww
> Last updated from sources: 29 Nov 2026

Say: "One sentence, one allow-listed citation, one update line. The number came
from the labeled fact, not from the language model."

## 1:45–2:30 — Stages stay in the API trace

Show the `trace.stages` object from the chat response (or
`/api/v1/trace/{request_id}`) and walk the five stages in order:

- **Loading** — `hdfc-flexi-cap.json`, crawl timestamp
- **Chunking** — `fact://hdfc-flexi-cap#expense_ratio`
- **Embedding** — `sentence-transformers/all-MiniLM-L6-v2`, dim 384
- **Retrieval** — `k: 5`, hit score 1.0, scheme/fact slots resolved
- **Generation** — model, validation, attempts, final validation `passed`

The chat UI intentionally does not display a process panel.

## 2:30–3:15 — Advice refusal

Type: **“Should I buy HDFC Flexi Cap?”**

Expected amber card:

> I can only share factual details listed on the Groww pages, so I can't advise
> on buying, selling or portfolio decisions.

Say: "No source is shown because no question was answered. This never reached
Groq. The trace records
`status: skipped_by_guardrail`, `reason: advice` — zero LLM tokens."

## 3:15–4:00 — PII block

Type: **“My PAN is ABCDE1234F, what is the exit load?”**

Expected amber card:

> I can't accept or process personal or account details such as PAN, Aadhaar,
> account numbers, OTPs, email addresses, or phone numbers. Please don't share
> them here.

Point out that the user bubble shows `ABCDE1234F` as `[REDACTED]`, and the PAN
does not appear in the answer, the logs, or the trace at
`/api/v1/trace/{request_id}`.

## 4:00–4:30 — Coverage gap (optional fourth card)

Type: **“Where can I download my account statement?”**

> That fact is not available in the supplied Groww pages.

## 4:30–5:00 — Metrics slide

```powershell
python -m eval.run_eval
```

| Metric | Target | Observed |
|--------|--------|----------|
| Factual accuracy (programmatic, 30 questions) | ≥ 90% | 100% |
| Citation validity | 100% | 100% |
| Refusal / guardrail correctness | 100% | 100% |
| Answers ≤ 3 sentences with update line | 100% | 100% |
| PII leaks | 0 | 0 |

`eval/results.csv` is the recorded evidence; `human_correct` is left blank for
a reviewer to label.

## Offline / no-Groq fallback card

If the model is unavailable, the factual card body is generated from
`data/facts.json`, for example:

> The expense ratio of HDFC Flexi Cap Fund - Direct Plan Growth is 0.74% as
> listed on Groww.

It still carries the same single citation and `Last updated` line, and the trace
shows `model: deterministic-template`, `validation: fallback_template`,
`final_validation: passed`. Never present the template as a model answer.
