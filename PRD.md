# PRD — Groww Mutual Fund FAQ Assistant

**Product:** Facts-only RAG assistant for HDFC Mutual Fund schemes on Groww
**Document owner:** Project team
**Status:** Draft v1.0
**Source document:** `ProblemStatement.txt`
**Last updated:** 2026-11-29

---

## 1. Executive summary

We are building a small, working FAQ assistant that answers **factual** questions about a fixed set of HDFC Mutual Fund schemes listed on Groww — expense ratio, exit load, minimum SIP, ELSS lock-in, riskometer, benchmark, and how to download statements.

Answers are grounded **only** in five official Groww pages, are **at most 3 sentences**, and always carry **exactly one citation link**. The assistant never gives investment advice, never compares or computes returns, and never accepts or stores PII.

The product is a demo-grade prototype whose secondary purpose is to make each stage of the RAG pipeline (Loading → Chunking → Embedding → Retrieval → Generation) **explicitly visible and separately implementable**, so the architecture can be reviewed stage by stage.

---

## 2. Problem statement

Retail investors comparing mutual fund schemes, and the support/content teams who answer the same factual questions repeatedly, need fast, trustworthy answers to narrow factual queries. Today this means scrolling long fund pages or trusting third-party blogs.

We need a scoped assistant that:

- Answers only verifiable facts from official public pages.
- Cites one source per answer.
- Refuses opinion, recommendation, and portfolio questions.
- Cannot be tricked into handling sensitive personal data.

---

## 3. Goals and success metrics

| # | Goal | Success metric (demo target) |
|---|------|------------------------------|
| G1 | Correct factual answers | ≥ 90% accuracy on a 30-question golden set |
| G2 | Every answer cited | 100% of answers contain exactly 1 valid corpus URL |
| G3 | Advice refusal works | 100% of advice/opinion prompts refused politely |
| G4 | Answer discipline | 100% of answers ≤ 3 sentences and include a "Last updated from sources" line |
| G5 | PII safety | 0 PII values echoed back or persisted |
| G6 | Stage visibility | Each RAG stage independently runnable and inspectable |
| G7 | Perceived quality | UI passes an internal "could Groww ship this?" review |

**Non-metric:** answer latency is a demo target of < 6s end-to-end (Groq generation dominates); not a hard requirement.

---

## 4. Non-goals

- No investment advice, recommendations, buy/sell/hold guidance, or portfolio construction.
- No return computation, comparison, ranking, or performance claims of any kind.
- No NAV history, charts, or market data beyond what the five pages state.
- No user accounts, login, saved history, or personalization.
- No crawling of internal links, sitemaps, or any page outside the approved five.
- No third-party blogs, forums, aggregators, or screenshots as sources.
- No production deployment, SLA, or scale commitments (demo scope).

---

## 5. Target users

| Persona | Need | What they get |
|---------|------|---------------|
| **Retail comparer** | "What's the exit load on this fund?" without reading a 2,000-word page | A 1–3 sentence answer plus the exact source page |
| **Support / content team** | Consistent, citable answers to repetitive MF questions | A reference answer with a link they can paste into a reply |
| **Reviewer / evaluator** (demo audience) | Confidence that the system is grounded and refuses correctly | Visible citations, refusal behavior, stage-level traceability |

---

## 6. Scope: corpus

**AMC:** HDFC Mutual Fund
**Source:** Groww only (`groww.in`)

| # | Role | Page | URL |
|---|------|------|-----|
| 1 | AMC overview | HDFC Mutual Fund | `https://groww.in/mutual-funds/amc/hdfc-mutual-funds` |
| 2 | Large Cap | HDFC Large Cap Fund – Direct Growth | `https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth` |
| 3 | Flexi Cap | HDFC Flexi Cap – Direct Plan Growth | `https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth` |
| 4 | ELSS | HDFC ELSS Tax Saver – Direct Plan Growth | `https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth` |
| 5 | Mid Cap | HDFC Mid Cap Fund – Direct Growth | `https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth` |

**Corpus rules**

- **C1** Exactly these 5 URLs. The loader hard-fails on any URL outside the allow-list.
- **C2** No following of internal links, "related funds", or pagination.
- **C3** Corpus is versioned by crawl date; every chunk stores `source_url`, `page_role`, `scheme_name`, `crawled_at`.
- **C4** If a question's answer is not present in the corpus (e.g. capital-gains statement steps may live on a help page we are not allowed to fetch), the assistant says so plainly and links the most relevant in-scope page. See FR-6.

---

## 7. Functional requirements

### FR-1 — Ingestion (Loading stage)

- Fetch the 5 approved URLs with a real browser user-agent, respect `robots.txt`, and rate-limit to ≤ 1 request/2s.
- Extract main content only; strip nav, footer, ads, app-download banners, "similar funds" carousels, and disclaimers boilerplate (retain the scheme's own risk disclaimer text as metadata, not as answer content).
- Normalize into a structured record: scheme name, plan/option, and labeled fact fields where detectable (expense ratio, exit load, min SIP, lock-in, riskometer, benchmark, AUM, fund managers).
- Persist a raw snapshot per URL for reproducibility and diffing.
- Record `crawled_at` timestamp → drives the "Last updated from sources" line.

### FR-2 — Chunking (Chunking stage)

- Chunk by **semantic section first, then fixed-size with overlap** (see §10 for the chosen strategy).
- Every chunk carries metadata: `chunk_id`, `source_url`, `scheme_name`, `section_heading`, `text`, `crawled_at`, `token_count`.
- No chunk may span two schemes; no chunk may span two section headings.

### FR-3 — Embedding (Embedding stage)

- Model: `sentence-transformers/all-MiniLM-L6-v2` (384-dim).
- Embeddings computed once at ingest; stored in ChromaDB alongside metadata.
- Query is embedded with the identical model and normalization settings.
- Embedding config (model name, version, dim, normalization) is recorded with the collection so a model change forces a re-index.

### FR-4 — Retrieval

- Top-k semantic search (default `k=5`) with optional metadata filter by detected scheme.
- Lightweight query understanding before search: detect **scheme** (large cap / flexi cap / ELSS / mid cap / AMC-wide) and **fact type** (expense ratio / exit load / min SIP / lock-in / riskometer / benchmark / statement download).
- If scheme is ambiguous and multiple schemes match, ask a one-line clarifying question instead of guessing.
- If top similarity score is below threshold, do **not** generate; return the "not covered" response (FR-6).
- Retrieved chunk IDs and scores are logged and optionally shown in a debug panel.

### FR-5 — Generation

- LLM: Groq API, model `qwen/qwen3.8-27b` (see Open Question Q1).
- Prompt is strictly grounded: answer only from supplied context, no outside knowledge, no arithmetic on returns.
- Output contract (enforced by schema + post-validation):
  - ≤ 3 sentences of body text.
  - Exactly **one** citation URL, chosen from the retrieved chunks' `source_url`.
  - A trailing line: `Last updated from sources: <crawled_at date>`.
  - No advice verbs (should/buy/sell/hold/recommend/invest in) in the answer body.
- If validation fails, regenerate once; on second failure, fall back to a deterministic templated answer built from the extracted fact field.

### FR-6 — Coverage-gap handling

- If the corpus does not contain the fact, respond: a single sentence stating the information is not available on the linked page, plus the closest in-scope URL, plus the "Last updated" line.
- Never invent a URL. Citation must be one of the 5 allow-listed URLs.

### FR-7 — Refusal of opinion / advice

- Classify intent before retrieval: `factual` vs `advice_or_opinion` vs `out_of_scope`.
- `advice_or_opinion` examples: "Should I buy HDFC Flexi Cap?", "Which is better?", "Is this a good fund for me?", "Will it give 15% returns?"
- Response: one polite, facts-only sentence + one relevant educational/in-scope link + disclaimer. No partial advice, no hedged recommendation.
- `out_of_scope` (unrelated topics, other AMCs, tax filing advice): polite decline + nearest in-scope link.

### FR-8 — PII guard

- Detect and refuse to process: PAN, Aadhaar, account numbers, OTPs, emails, phone numbers, and similar identifiers — both on input and before logging.
- On detection: do not store the raw input; respond with a fixed message explaining the assistant does not handle personal or account data, and point to the official statement-download path.
- No PII in logs, traces, or the vector store. Logging is redaction-first.

### FR-9 — No performance claims

- Blocked intents: return comparisons, CAGR/absolute return calculation, "best performing", star ratings.
- Response template: state that performance data is not provided here, link the official factsheet / scheme page, add disclaimer.

### FR-10 — UI

See §12. Requirements: welcome line, 3 example questions, persistent "Facts-only. No investment advice." note, chat layout with input pinned to bottom and answers above, visible citation card, refusal styling, mobile-responsive.

### FR-11 — Observability (demo-grade)

- Per-request trace: detected intent, detected scheme/fact, retrieved chunk IDs + scores, prompt tokens, model output, validation result.
- A collapsible "How this answer was built" panel in the UI showing the 4 RAG stages for the current query — this directly serves the "each stage explicitly mentioned" goal.

---

## 8. Architecture — four explicit RAG stages

The system is deliberately structured as four independent, separately runnable phases.

```
┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│  1. LOADING  │──▶│ 2. CHUNKING  │──▶│ 3. EMBEDDING │──▶│ 4. RETRIEVAL │
│  fetch 5 URLs│   │ semantic +   │   │ MiniLM-L6-v2 │   │ Chroma top-k │
│  extract     │   │ fixed window │   │ 384-d, once  │   │ + metadata   │
│  metadata    │   │ + metadata   │   │ at ingest    │   │ filter       │
└──────────────┘   └──────────────┘   └──────────────┘   └──────┬───────┘
                                                                │
                                                    ┌───────────▼───────────┐
                                                    │  5. GENERATION        │
                                                    │  intent gate → Groq   │
                                                    │  grounded, 3-sentence │
                                                    │  + 1 citation         │
                                                    └───────────────────────┘
```

| Stage | Phase | Input | Output artifact | Independently testable |
|-------|-------|-------|-----------------|------------------------|
| Loading | Phase 1 | 5 allow-listed URLs | `data/raw/*.json` snapshots | Yes — diff against previous crawl |
| Chunking | Phase 2 | Raw snapshots | `data/chunks.jsonl` | Yes — inspect chunk boundaries |
| Embedding | Phase 3 | Chunks | Chroma collection `hdfc_mf` | Yes — inspect vectors/collection stats |
| Retrieval | Phase 4 | Query text | Ranked chunks + scores | Yes — golden-set recall |
| Generation | Phase 5 | Query + chunks | Answer object | Yes — schema + guardrail tests |

**Deliberate design choice:** stages communicate through files/collections, not in-memory objects, so each can be re-run, inspected, and demoed on its own.

---

## 9. Tech stack

| Layer | Choice | Notes |
|-------|--------|-------|
| Language | Python 3.11+ | |
| Backend | FastAPI + Uvicorn | `/chat`, `/health`, `/debug/trace` |
| Scraping | `httpx` + `selectolax`/`BeautifulSoup` | Allow-list enforced in code |
| Embeddings | `sentence-transformers` — `all-MiniLM-L6-v2` | CPU is sufficient |
| Vector store | ChromaDB (persistent, local) | Cosine distance |
| LLM | Groq API — `qwen/qwen3.8-27b` | Key via `.env` → `GROQ_API_KEY` |
| Frontend | React + Vite + Tailwind | Chat shell, citation cards |
| Config | `pydantic-settings` + `.env` | Model names, k, thresholds |

---

## 10. Chunking strategy (proposed)

**Chosen:** heading-aware recursive splitting with a token budget and overlap.

1. Split each page by its H2/H3 section headings (e.g. "Expense Ratio", "Exit Load", "Fund Details", "Minimum Investments").
2. Within each section, split on paragraph/list boundaries to a target of **~350 tokens**, with **~60 token overlap**.
3. Merge adjacent fragments smaller than 80 tokens into their neighbour to avoid orphan facts.
4. Prefix each chunk with a context header at embed time: `"{scheme_name} — {section_heading}"`. This measurably improves MiniLM retrieval on short numeric facts.
5. Keep the labeled fact fields (expense ratio, exit load, etc.) as structured key–value records in addition to prose chunks, so FR-5's deterministic fallback and FR-8's templated answers have a reliable source.

**Why:** fund pages are semi-structured fact sheets; heading-aware chunking keeps "Exit load: 1%" attached to the "Exit load" label rather than a generic disclaimer, and the structured side-channel makes the 3-sentence + 1-citation contract enforceable.

---

## 11. Data model

**Chunk record**

```json
{
  "chunk_id": "hdfc-elss-tax-saver#exit-load#0",
  "source_url": "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth",
  "page_role": "elss",
  "scheme_name": "HDFC ELSS Tax Saver Fund - Direct Plan Growth",
  "section_heading": "Exit Load",
  "fact_type": "exit_load",
  "text": "...",
  "token_count": 312,
  "crawled_at": "2026-11-29T10:12:00+05:30"
}
```

**Fact record (structured side-channel)**

```json
{
  "scheme_name": "HDFC ELSS Tax Saver Fund - Direct Plan Growth",
  "fact_type": "lock_in",
  "value": "3 years",
  "source_url": "...",
  "crawled_at": "2026-11-29T10:12:00+05:30"
}
```

**Answer object (API response)**

```json
{
  "type": "answer" | "refusal" | "coverage_gap" | "clarify" | "pii_block",
  "answer": "string (<=3 sentences)",
  "citation": { "title": "...", "url": "..." },
  "last_updated": "2026-11-29",
  "disclaimer": "Facts-only. No investment advice.",
  "trace": { "intent": "...", "scheme": "...", "fact_type": "...", "chunks": [{"id":"...","score":0.83}] }
}
```

---

## 12. UI / UX specification

**Layout:** Claude/ChatGPT-style chat shell. Answers stack top-down; input pinned to the bottom. Groww-adjacent visual language — clean white surface, deep navy text, Groww green accent, generous whitespace, rounded 12–16px cards.

```
┌───────────────────────────────────────────────────────────┐
│  Groww · Mutual Fund Facts            Facts-only badge    │
├───────────────────────────────────────────────────────────┤
│                                                           │
│   Ask a factual question about HDFC Mutual Fund schemes.  │
│   Answers come only from official Groww pages.            │
│                                                           │
│   ┌─────────────────┐ ┌──────────────────┐ ┌────────────┐ │
│   │ Expense ratio of│ │ ELSS lock-in     │ │ Minimum SIP│ │
│   │ HDFC Flexi Cap? │ │ period?          │ │ amount?    │ │
│   └─────────────────┘ └──────────────────┘ └────────────┘ │
│                                                           │
│   ── user bubble (right, green tint) ───────────────      │
│   ── assistant card (left, white, border) ──────────      │
│        Answer (<=3 sentences)                             │
│        ┌───────────────────────────────────────────┐      │
│        │ 🔗 HDFC ELSS Tax Saver — Groww    ↗       │      │
│        └───────────────────────────────────────────┘      │
│        Last updated from sources: 29 Nov 2026             │
│        ▸ How this answer was built                        │
│                                                           │
├───────────────────────────────────────────────────────────┤
│  [ Ask about expense ratio, exit load, lock-in…   ]  ➤    │
│  Facts-only. No investment advice.                        │
└───────────────────────────────────────────────────────────┘
```

**UI requirements**

| ID | Requirement |
|----|-------------|
| UI-1 | Welcome line + exactly 3 clickable example questions on first load |
| UI-2 | Example questions cover 3 different fact types and 3 different schemes |
| UI-3 | Persistent disclaimer: "Facts-only. No investment advice." — visible at input, not only in a footer |
| UI-4 | Every answer card shows one citation as a distinct, clickable, `target="_blank"` card with the page title |
| UI-5 | "Last updated from sources: DD Mon YYYY" rendered in muted type under each answer |
| UI-6 | Refusals use a visually distinct (neutral/amber) style, never the success/answer style, and still include one link |
| UI-7 | PII-block responses never echo the detected value back |
| UI-8 | Collapsible "How this answer was built" showing Loading → Chunking → Embedding → Retrieval → Generation for that query |
| UI-9 | Loading state, streaming or progressive reveal, and empty/error states |
| UI-10 | Responsive down to 390px; keyboard accessible; input autofocuses on load |
| UI-11 | No dark patterns: no "invest now", no CTA buttons, no scheme promo tiles |

---

## 13. Guardrails and compliance matrix

| Risk | Control | Where enforced | Test |
|------|---------|----------------|------|
| Advice given | Intent classifier + refusal template + advice-verb scan | Pre-retrieval gate + post-generation validation | 10 adversarial advice prompts |
| Hallucinated fact | Grounded prompt + similarity threshold + citation must be in allow-list | Retrieval + post-validation | 30-question golden set |
| Fabricated URL | Citation validated against the 5-URL allow-list | Post-validation | Unit test |
| Performance claim | Blocked intent + no-arithmetic instruction | Gate + prompt | 5 return-comparison prompts |
| PII ingestion | Regex/NER detector, redaction-first logging | Pre-LLM, pre-log | 6 PII fixtures |
| Out-of-scope corpus | URL allow-list in loader | Loading stage | Loader rejects 6th URL |
| Stale facts | `crawled_at` surfaced in every answer | Generation + UI | Snapshot date rendered |
| Over-long answers | Sentence-count validator | Post-validation | Schema test |

---

## 14. Evaluation plan

**Golden set:** 30 questions — 18 factual (spread across all 4 schemes × fact types), 6 advice/opinion, 3 PII, 3 coverage-gap/out-of-scope.

**Metrics**

- Factual accuracy (human-labeled correct/incorrect)
- Citation validity rate (must be 100%)
- Citation relevance (does the link actually contain the fact?)
- Refusal correctness rate
- Sentence-count compliance
- Retrieval recall@5 on labeled chunks
- PII leak count (must be 0)

**Method:** scripted eval runner writes `eval/results.csv`; a reviewer fills the human-label column; results feed the demo slides.

---

## 15. Implementation phases

| Phase | Scope | Deliverable | Exit criteria |
|-------|-------|-------------|---------------|
| **P0 — Setup** | Repo scaffold, env, allow-list config, Groq key check | Runnable skeleton | `/health` returns 200 |
| **P1 — Loading** | Fetch + extract 5 pages, raw snapshots, structured facts | `data/raw/*.json` | All 5 pages parse; expense ratio + exit load extracted for all 4 schemes |
| **P2 — Chunking** | Heading-aware splitter, metadata, chunk report | `data/chunks.jsonl` | No cross-scheme chunks; avg 250–400 tokens; spot-check passes |
| **P3 — Embedding** | MiniLM embeddings → Chroma persistent collection | Chroma `hdfc_mf` | Count matches chunk count; sample query returns sane neighbours |
| **P4 — Retrieval** | Query understanding, top-k, threshold, scheme filter | `/retrieve` debug endpoint | recall@5 ≥ 0.85 on labeled set |
| **P5 — Generation** | Intent gate, grounded prompt, output schema, fallback templates | `/chat` | 3-sentence + 1-citation contract holds on golden set |
| **P6 — Guardrails** | Refusal, PII, performance, coverage-gap paths | Guardrail suite | All adversarial tests pass |
| **P7 — UI** | Chat shell, citation cards, stage-trace panel | Deployed local app | UI review sign-off |
| **P8 — Eval & polish** | Golden-set run, fixes, demo script | `eval/results.csv` + demo | Targets in §3 met |

Each phase is demoable on its own — this is a hard requirement, not a nice-to-have.

---

## 16. Risks and mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Groww page structure changes | Extraction breaks | Snapshot + schema-check on load; fail loudly |
| Facts split across JS-rendered sections | Missing facts | Render with a headless browser if static fetch misses labeled fields |
| Groq model ID / availability changes | Generation fails | Model name in config; fallback to another Groq chat model; template fallback for common facts |
| Ambiguous scheme in query | Wrong citation | Clarify instead of guess (FR-4) |
| "Statement download" not in the 5 pages | Coverage gap on a demo question | FR-6 path + pick a different demo example, or link AMC overview if it covers it |
| MiniLM weak on numeric facts | Retrieval misses | Context-prefixed chunks + structured fact lookup side-channel |
| Citation looks like endorsement | Compliance concern | Neutral citation card, no CTA, persistent disclaimer |

---

## 17. Open questions

| # | Question | Owner | Default if unresolved |
|---|----------|-------|------------------------|
| Q1 | The stated model `qwen/qwen3.8-27b` should be validated against Groq's current model list before build; exact ID may differ. | Eng | Verify at P0; keep ID in config only |
| Q2 | Do the 5 pages actually contain statement-download / capital-gains guidance, or is that a guaranteed coverage gap? | Eng | Treat as coverage gap; use a different demo question |
| Q3 | Should the "Last updated from sources" date be crawl date or a date parsed from page content? | Product | Crawl date |
| Q4 | Is a clarifying question acceptable UX, or should we always default to the most recent scheme discussed? | Product | Clarify once, then default |
| Q5 | Is streaming output required for the demo feel? | Product | Nice-to-have in P7 |

---

## 18. Acceptance criteria (definition of done)

1. [x] All 5 approved pages load, extract, chunk, embed, and are retrievable; a 6th URL is rejected.
2. [x] A user can ask any of the six fact types for any of the 4 schemes and receive a correct, ≤3-sentence answer with exactly one valid Groww citation and a "Last updated from sources" line.
3. [x] Advice/opinion prompts are refused politely with one relevant link; no recommendation language appears anywhere in the output.
4. [x] PII inputs are blocked without being echoed, logged, or stored.
5. [x] Return/performance questions produce no computed or compared figures.
6. [x] The UI matches §12: welcome line, 3 example questions, bottom-pinned input, citation cards, persistent facts-only disclaimer, responsive.
7. [x] The "How this answer was built" panel shows all four RAG stages for a live query.
8. [x] Each stage can be run and inspected independently from the CLI.
9. [x] Golden-set results are recorded in `eval/results.csv` and meet the §3 targets (human-correct column left blank for reviewer labelling).

---

## 19. Appendix — reference answer shapes

**Factual**
> HDFC ELSS Tax Saver Fund – Direct Plan Growth has a statutory lock-in of 3 years from the date of investment. Units cannot be redeemed before this period ends.
> 🔗 HDFC ELSS Tax Saver Fund – Direct Plan Growth — Groww
> Last updated from sources: 29 Nov 2026

**Advice refusal**
> I can only share factual details about these schemes and can't advise on whether to buy or sell. You can review the official scheme page for objective details like expense ratio, exit load, and lock-in.
> 🔗 HDFC Flexi Cap – Direct Plan Growth — Groww
> Facts-only. No investment advice.

**PII block**
> I can't accept or process personal or account details such as PAN, Aadhaar, account numbers, OTPs, email addresses, or phone numbers. Please don't share them here.
> 🔗 HDFC Mutual Fund — Groww
> Facts-only. No investment advice.

**Coverage gap**
> That information isn't available on the official pages I'm limited to. You can check the scheme page for the details it does publish.
> 🔗 HDFC Mutual Fund — Groww
> Last updated from sources: 29 Nov 2026

---

*End of PRD.*
