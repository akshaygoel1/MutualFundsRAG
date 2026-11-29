# Implementation Plan — Phase-by-Phase Build Guide

**Status:** Draft v1.0
**Derived from:** `architecture.md`, `PRD.md`, `ProblemStatement.txt`
**Last updated:** 2026-11-29
**Audience:** The coding agent / implementer

---

## 1. How to use this document

Build strictly in order **P0 → P8**. Each phase ends with a runnable artifact and a short demo checkpoint. Do not start a later phase until the previous phase's **Exit criteria** all pass.

```
P0 Setup ──▶ P1 Loading ──▶ P2 Chunking ──▶ P3 Embedding ──▶ P4 Retrieval
                                                                   │
                                                                   ▼
              P8 Eval ◀── P7 UI ◀── P6 Guardrails ◀── P5 Generation
```

**Rule from architecture A1:** every stage must be runnable from the CLI *without the server*. If you find yourself wiring a stage directly into an HTTP handler to "make it work", stop — write the artifact first.

**Working conventions**

- One commit per phase checkpoint: `P0: setup`, `P1: loading stage`, … `P8: eval`.
- Keep `data/` gitignored; commit only code, config, tests, and `eval/golden_set.json`.
- All config goes through `config/settings.py`; no hard-coded model names, paths, URLs, or thresholds.
- Every new function that can fail gets a clear exception message naming the stage.

---

## 2. Phase summary

| Phase | Name | Stage | Key deliverable | Demo checkpoint |
|-------|------|-------|-----------------|-----------------|
| P0 | Setup & contracts | — | `pyproject.toml`, config, settings, `/health`, `.env.example` | `curl /health` returns 200 |
| P1 | Loading | **Loading** | 5 raw snapshots + structured facts | Print extracted expense ratio/exit load for 4 schemes |
| P2 | Chunking | **Chunking** | `data/chunks.jsonl` + chunk report | Inspect 3 chunks, show boundaries |
| P3 | Embedding | **Embedding** | Chroma `hdfc_mf` + `facts.json` | Sample query returns sane neighbours |
| P4 | Retrieval | **Retrieval** | router + `search()` + `/retrieve` | "ELSS lock-in?" returns the right chunk |
| P5 | Generation | Generation | grounded prompt, Groq client, validator, `/chat` | First cited 3-sentence answer |
| P6 | Guardrails | Cross-cutting | PII, advice, performance, coverage-gap, templates | 4 refusal paths respond correctly |
| P7 | UI | Presentation | React chat shell, citation/trace panels | Full chat flow in browser |
| P8 | Eval & polish | Cross-cutting | `eval/results.csv`, fixes, demo script | Golden-set targets met |

---

# P0 — Setup & contracts

**Goal:** a runnable skeleton with all configuration, data contracts, and the health endpoint. No crawling, no LLM calls yet.

**Depends on:** nothing
**Effort estimate:** 0.5 day

## Files to create

```text
pyproject.toml
.gitignore
.env.example
config/settings.py
config/sources.yaml
config/prompts.py          (placeholder: constants only)
pipeline/artifacts.py
pipeline/__main__.py       (commands: check, load, chunk, embed, all)
app/main.py
app/api.py                 (only /health implemented)
tests/test_settings.py
README.md                  (short: setup + phase commands)
```

## Tasks

**P0.1 — Project scaffold**
- [ ] `pyproject.toml` with Python ≥3.11 and dependencies:
  `fastapi`, `uvicorn[standard]`, `httpx`, `beautifulsoup4` (or `selectolax`), `lxml`,
  `sentence-transformers`, `chromadb`, `pydantic`, `pydantic-settings`, `pyyaml`,
  `python-dotenv`, `pytest`, `httpx` (test client).
- [ ] `.gitignore`: `.env`, `data/`, `__pycache__/`, `.venv/`, `node_modules/`, `eval/results.csv`.
- [ ] `.env.example` exactly matching architecture §10, with `GROQ_API_KEY=` left empty.

**P0.2 — Allow-list source of truth**
- [ ] Create `config/sources.yaml` with exactly 5 entries. Suggested shape:

```yaml
sources:
  - slug: hdfc-amc-overview
    role: amc_overview
    scheme_name: HDFC Mutual Fund
    url: https://groww.in/mutual-funds/amc/hdfc-mutual-funds
  - slug: hdfc-large-cap
    role: large_cap
    scheme_name: HDFC Large Cap Fund - Direct Growth
    url: https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth
  - slug: hdfc-flexi-cap
    role: flexi_cap
    scheme_name: HDFC Flexi Cap Fund - Direct Plan Growth
    url: https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth
  - slug: hdfc-elss
    role: elss
    scheme_name: HDFC ELSS Tax Saver Fund - Direct Plan Growth
    url: https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth
  - slug: hdfc-mid-cap
    role: mid_cap
    scheme_name: HDFC Mid Cap Fund - Direct Growth
    url: https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth
allowed_hosts: [groww.in]
fact_types: [expense_ratio, exit_load, min_sip, lock_in, riskometer, benchmark, aum, fund_manager]
```

- [ ] `Settings` loads `.env` and `sources.yaml`, validates 5 entries, unique slugs, `groww.in` host, and that `GROQ_API_KEY` is present **only when generation is invoked** (do not fail `/health` on a missing key during P0–P4).

**P0.3 — Data contracts**
- [ ] `pipeline/artifacts.py` defines Pydantic models: `RawPage`, `FactRecord`, `Chunk`, `RetrievedChunk`, `AnswerOut`, `TraceOut`.
- [ ] Helpers: `write_json`, `read_jsonl`, `write_jsonl`, `slugify`, `utc_now_iso`.
- [ ] All models use the field names from architecture §6.2 / PRD §11 exactly — later phases depend on them.

**P0.4 — CLI dispatcher**
- [ ] `python -m pipeline check` prints loaded settings, 5 URLs, model names, thresholds, and data dir status.
- [ ] Subcommands `load|chunk|embed|all` exist but raise `NotImplementedError` until their phases.
- [ ] `python -m pipeline all` runs stages in order when implemented.

**P0.5 — Health endpoint**
- [ ] `GET /health` returns `{status, version, corpus: {collection_ready, chunk_count, crawled_at}}`.
- [ ] Missing corpus → `503` with message `run 'python -m pipeline all'` (architecture §12).

**P0.6 — Verify Groq model (PRD Q1 / architecture Q1)**
- [ ] Check the active Groq model list against `qwen/qwen3.8-27b` and record the verified ID in `.env.example` comment.
- [ ] If it differs, keep the env var name `GROQ_MODEL` and note the substitute in `README.md`. **Do not hard-code the model in code.**

## Verify

```powershell
python -m pipeline check
pytest tests/test_settings.py
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/health
```

## Exit criteria

- [ ] `python -m pipeline check` lists exactly 5 allow-listed URLs.
- [ ] Adding a 6th URL to `sources.yaml` makes `check` fail with `CorpusViolation`.
- [ ] `/health` returns 200 (or documented 503 when corpus missing).
- [ ] `.env` is gitignored; `.env.example` contains no real key.
- [ ] Groq model ID verified or explicitly substituted with a note.

**Demo checkpoint:** show `pipeline check` output and the `/health` JSON side by side.

---

# P1 — Loading stage

**Goal:** fetch only the 5 approved pages, extract clean content plus labeled fact fields, persist reproducible snapshots.

**Depends on:** P0
**Effort estimate:** 0.5–1 day

## Files to create/modify

```text
pipeline/stage1_load.py
tests/test_loader_allowlist.py
tests/fixtures/amc_overview.html    (saved sample for offline tests)
data/raw/*.json                     (generated, gitignored)
```

## Tasks

**P1.1 — Guarded fetcher**
- [ ] `fetch(url)` asserts `url in ALLOWED_URLS` before any network call; raise `CorpusViolation` otherwise.
- [ ] Custom user-agent, `timeout=15s`, respect `robots.txt` via `urllib.robotparser`, rate-limit ≤1 request / 2s.
- [ ] On non-200 or robots disallow: log stage-named error, keep previous snapshot, abort the stage (never partially publish).

**P1.2 — DOM extraction**
- [ ] Parse HTML; drop `nav`, `footer`, `script`, `style`, ad slots, app-download banners, "similar funds" carousels.
- [ ] Walk remaining DOM in document order; emit blocks `(heading_path, text, list_items)`.
- [ ] Move scheme risk-disclaimer blocks to `metadata.disclaimer_text`; exclude from answer text.
- [ ] Preserve `source_url` and `title` from the page.

**P1.3 — Labeled fact extraction**
- [ ] For each scheme page, regex + heading-proximity extraction of:
  `expense_ratio`, `exit_load`, `min_sip`, `lock_in`, `riskometer`, `benchmark`, `aum`, `fund_manager`.
- [ ] Patterns should tolerate growth/direct plan wording and both "Expense Ratio" and "TER".
- [ ] Missing labels → append to `extraction_gaps` with the field name; **never guess a value**.

**P1.4 — Snapshot write**
- [ ] Write `data/raw/<slug>.json` with:
  `slug`, `role`, `scheme_name`, `url`, `title`, `crawled_at`, `blocks[]`, `facts{}`, `disclaimer_text`, `extraction_gaps[]`.
- [ ] If a page looks JS-rendered (no fact labels in HTML), record `render_mode: "static_incomplete"` and continue — do **not** silently add Playwright yet (architecture Q2).

**P1.5 — Allow-list tests**
- [ ] Test loader rejects a 6th URL with no network call.
- [ ] Test extraction on a saved fixture HTML fixture produces 4 expected fact fields.
- [ ] Test `extraction_gaps` is populated, not an exception, for a fixture missing a label.

## Verify

```powershell
python -m pipeline load
python -c "import json,glob; [print(f.split('\\')[-1], list(json.load(open(f))['facts'].keys())) for f in glob.glob('data/raw/*.json')]"
pytest tests/test_loader_allowlist.py
```

## Exit criteria

- [ ] 5 snapshots exist; each has a non-empty `blocks[]` and a `crawled_at` timestamp.
- [ ] Expense ratio and exit load extracted for all 4 scheme pages (PRD P1 exit criterion), or gaps explicitly listed.
- [ ] A 6th URL is rejected without any HTTP request.
- [ ] No internal links were followed (verify by counting unique URLs fetched = 5).

**Demo checkpoint:** print a table `scheme | expense_ratio | exit_load | gaps` from the snapshots.

**Pitfalls:** Groww may render facts client-side. If static HTML has no labels, finish P1 with `render_mode: static_incomplete`, then decide on a headless-browser fallback as a scoped P1.7 task with reviewer sign-off.

---

# P2 — Chunking stage

**Goal:** turn snapshots into heading-aware, bounded, metadata-rich chunks that never mix schemes.

**Depends on:** P1
**Effort estimate:** 0.5 day

## Files to create/modify

```text
pipeline/stage2_chunk.py
tests/test_chunker.py
data/chunks.jsonl, data/chunk_report.json   (generated)
```

## Tasks

**P2.1 — Section splitting**
- [ ] For each snapshot, split `blocks[]` at H2/H3 heading boundaries into sections.
- [ ] Carry `section_heading` from the nearest heading; blocks before the first heading get `"Overview"`.

**P2.2 — Window packing**
- [ ] Pack paragraph/list blocks into windows targeting `CHUNK_TOKENS=350` using the tokenizer bundled with MiniLM (or `tiktoken` if easier — document the choice).
- [ ] Overlap `CHUNK_OVERLAP=60` tokens between windows **within the same section only**.
- [ ] Merge trailing fragments <80 tokens into the previous window.

**P2.3 — Metadata & IDs**
- [ ] `chunk_id = "{slug}#{heading_slug}#{index}"` — deterministic across reruns.
- [ ] Fields: `chunk_id`, `source_url`, `page_role`, `scheme_name`, `section_heading`, `fact_type`, `text`, `token_count`, `crawled_at`.
- [ ] `fact_type` derived by matching heading + snapshot facts against `fact_types` list.

**P2.4 — Boundary assertions**
- [ ] Assert every chunk's `scheme_name` matches its source snapshot.
- [ ] Assert no chunk text contains a heading from another section (spot-check + automated check on heading strings).
- [ ] Write `data/chunk_report.json`: count per scheme, min/mean/max tokens, assertion results.

**P2.5 — Tests**
- [ ] Fixture with two schemes and three headings → assert no cross-scheme/cross-heading chunks.
- [ ] Assert token counts within 80–450.
- [ ] Assert rerunning produces identical `chunk_id` set (idempotency).

## Verify

```powershell
python -m pipeline chunk
Get-Content data/chunks.jsonl -TotalCount 3
Get-Content data/chunk_report.json
pytest tests/test_chunker.py
```

## Exit criteria

- [ ] `chunks.jsonl` non-empty; counts per scheme plausible (≥2 chunks per scheme).
- [ ] Average token count 250–400 (PRD P2 exit criterion).
- [ ] All boundary assertions pass.
- [ ] Rerun produces identical chunk IDs.

**Demo checkpoint:** show one chunk per scheme with its `section_heading` and metadata highlighted.

---

# P3 — Embedding stage

**Goal:** build the Chroma collection and the structured fact side-channel from chunks.

**Depends on:** P2
**Effort estimate:** 0.5–1 day (model download dominates)

## Files to create/modify

```text
pipeline/stage3_embed.py
tests/test_embed.py
data/chroma/, data/facts.json   (generated)
```

## Tasks

**P3.1 — Model loader (singleton)**
- [ ] `get_embedder()` caches one `SentenceTransformer(EMBEDDING_MODEL)` instance per process.
- [ ] `embed_one(text)` and `embed_many(texts)` L2-normalize embeddings; assert dim == 384.

**P3.2 — Context prefixing**
- [ ] At embed time only: `"{scheme_name} — {section_heading}\n{text}"`.
- [ ] Store unprefixed `text` in Chroma metadata so citations and display stay clean.

**P3.3 — Collection management**
- [ ] Compute `config_hash` from model name + dim + normalization + chunking config.
- [ ] Read existing collection metadata; on mismatch, delete and recreate with `hnsw:space=cosine`.
- [ ] Upsert `(ids, embeddings, metadatas, documents)` where `ids = chunk_id`.
- [ ] Collection metadata: `embedding_model`, `dim`, `normalization`, `config_hash`, `crawled_at`.

**P3.4 — Fact side-channel**
- [ ] Merge `facts{}` from all raw snapshots into `data/facts.json` as a list of `FactRecord`s with `source_url` and `crawled_at` (PRD §11 shape).
- [ ] Facts with missing values are omitted, not written as empty strings.

**P3.5 — Tests**
- [ ] Collection count equals chunk count.
- [ ] Sample query `"ELSS lock-in period"` returns an ELSS chunk in top-3.
- [ ] Changing `EMBEDDING_MODEL` in settings triggers collection rebuild (test with a temp path).

## Verify

```powershell
python -m pipeline embed
python -c "import chromadb; c=chromadb.PersistentClient(path='data/chroma').get_collection('hdfc_mf'); print(c.count(), c.metadata)"
pytest tests/test_embed.py
```

## Exit criteria

- [ ] Chroma count == chunk count; cosine space; metadata correct.
- [ ] `facts.json` contains labeled facts for all 4 schemes with source URLs.
- [ ] Sample query returns sane neighbours; a config change forces re-index.

**Demo checkpoint:** run 3 sample queries against Chroma directly and print top-3 IDs + distances.

---

# P4 — Retrieval stage

**Goal:** query understanding + semantic search with metadata filtering, exposed through a debug endpoint.

**Depends on:** P3
**Effort estimate:** 1 day

## Files to create/modify

```text
pipeline/stage4_retrieve.py
app/router.py
app/api.py            (add /api/v1/retrieve)
tests/test_retrieval.py
```

## Tasks

**P4.1 — Router aliases**
- [ ] `SCHEME_ALIASES`: `flexi`, `flexicap`, `hdfc equity` → `flexi_cap`; `elss`, `tax saver` → `elss`; `large cap`, etc.
- [ ] `FACT_PATTERNS`: expense/TER, exit load, min SIP, lock-in, riskometer, benchmark, statement-download.
- [ ] `parse_query(text) -> {scheme, fact_type, ambiguous: bool, candidates: []}`.
- [ ] Multiple scheme matches with no tie-breaker → `ambiguous=True`; return candidates for the clarify response.

**P4.2 — Metadata filters**
- [ ] `build_filter(scheme, fact_type)` builds Chroma `where` clauses; `None` → no filter.
- [ ] Prefer `scheme` filter over `fact_type` when only one is resolved; combine with `$and` when both are.

**P4.3 — Fact lookup first**
- [ ] If both `scheme` and `fact_type` resolved, look up `facts.json`; prepend a `RetrievedChunk` with `source_url` and `score=0.0` (highest confidence) so citation selection is deterministic.
- [ ] Do not duplicate a fact chunk already returned by vector search.

**P4.4 — Search & threshold**
- [ ] Implement `search()` per architecture §7.4; convert distance → `score = 1 - distance` for display.
- [ ] Drop hits with distance > `SIMILARITY_THRESHOLD=0.42`; if fewer than `MIN_CHUNKS` remain, set `coverage_gap=True`.
- [ ] Return ranked `RetrievedChunk` list with `chunk_id`, `text`, `source_url`, `score`, `scheme_name`.

**P4.5 — Debug endpoint**
- [ ] `POST /api/v1/retrieve {question}` → `{scheme, fact_type, ambiguous, chunks[], coverage_gap}`.
- [ ] Include query embedding model and threshold in response for debuggability.

**P4.6 — Tests / recall check**
- [ ] 12 labeled queries across 4 schemes × 3 fact types: correct chunk in top-5 for ≥85%.
- [ ] "What is the lock-in for ELSS?" resolves `scheme=elss`, `fact_type=lock_in`.
- [ ] "Compare fees" with no scheme → `ambiguous=False`, no filter, still returns chunks.

## Verify

```powershell
python -m pipeline retrieve "ELSS lock-in?"
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
curl -X POST http://127.0.0.1:8000/api/v1/retrieve -H "Content-Type: application/json" -d '{"question":"Expense ratio of HDFC Flexi Cap?"}'
pytest tests/test_retrieval.py
```

## Exit criteria

- [ ] recall@5 ≥ 0.85 on the labeled subset (PRD P4 exit criterion).
- [ ] Fact lookup wins when both slots are resolved.
- [ ] Ambiguity and low-score paths return explicit flags, not silent guesses.

**Demo checkpoint:** show `/retrieve` output with highlighted `chunk_id`, `score`, and `source_url`.

**Tuning note:** if MiniLM is weak on numeric facts, improve the context prefix or add fact-label synonyms before touching the threshold. Never loosen the threshold just to make a bad answer appear.

---

# P5 — Generation stage

**Goal:** first real cited answer. Grounded prompt + Groq call + strict output validation with fallback.

**Depends on:** P4
**Effort estimate:** 1 day

## Files to create/modify

```text
pipeline/stage5_generate.py
config/prompts.py             (implement grounded prompt)
app/groq_client.py
app/validator.py
app/api.py                    (add POST /api/v1/chat)
tests/test_validator.py
```

## Tasks

**P5.1 — Grounded prompt**
- [ ] System prompt (in `config/prompts.py`) states:
  answer only from context; ≤3 sentences; exactly one URL from the provided list;
  no advice; no calculations; add the `Last updated from sources:` line; if context lacks the fact, say so.
- [ ] User message contains: question, context blocks `(text, source_url)`, crawl date, citation allow-list for this request.
- [ ] No credentials, PII, or raw snapshots in the payload.

**P5.2 — Groq client**
- [ ] Use Groq SDK with `GROQ_MODEL`, timeout `REQUEST_TIMEOUT_S=20`, one retry on 429/timeout.
- [ ] Missing key → clear `ConfigurationError`, handled by `/health` and `/chat` as a setup message.
- [ ] Parse response text into `{body, citation, last_updated}` (or parse the whole thing and let the validator normalize).

**P5.3 — Validator (architecture §7.5)**
- [ ] Check 1: sentence count ≤3 via sentence splitter (not `len(split('.'))` — handle decimals like `2.5%`).
- [ ] Check 2: exactly one URL; must be in the global 5-URL allow-list **and** in retrieved `source_url` values.
- [ ] Check 3: trailing line regex `^Last updated from sources: \d{4}-\d{2}-\d{2}$`.
- [ ] Check 4: forbidden advice phrases in body (`should`, `buy`, `sell`, `hold`, `recommend`, `invest in`, `better than`, `best`).
- [ ] Check 5: every number in the body appears verbatim in supplied context (allow crawl-date numerals).
- [ ] `validate() -> (ok, errors[])`; errors are human-readable and appended to the retry prompt.

**P5.4 — Retry and fallback**
- [ ] First invalid → second Groq call with errors appended and an explicit "fix only these issues" instruction.
- [ ] Second invalid or Groq failure → deterministic template from `facts.json` (see P6.5 templates; implement the factual one now).
- [ ] Template must itself pass all 5 validator checks.

**P5.5 — Citation selection**
- [ ] Implement architecture §7.6 algorithm as `choose_citation(chunks, fact_hit)`.
- [ ] Never emit a URL assembled from model output; always copy from metadata.

**P5.6 — `/chat` endpoint (basic happy path)**
- [ ] Wire router → retrieval → generation → validator → `AnswerOut` with `type="answer"`.
- [ ] Include the `trace` skeleton with all 5 stage keys (guardrails stubbed for now).

**P5.7 — Tests**
- [ ] Validator unit tests for all 5 checks, including a numeric hallucination case.
- [ ] Integration test with mocked Groq client returns a valid `AnswerOut`.

## Verify

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
curl -X POST http://127.0.0.1:8000/api/v1/chat -H "Content-Type: application/json" -d '{"question":"What is the expense ratio of HDFC Flexi Cap?"}'
pytest tests/test_validator.py
```

## Exit criteria

- [ ] A real question returns ≤3 sentences, exactly one valid Groww URL, and a `Last updated from sources:` line.
- [ ] Validator rejects fabricated URLs, fabricated numbers, 4+ sentences, and advice phrasing in unit tests.
- [ ] Retry/fallback path exercised with a mocked invalid response.
- [ ] No key or PII appears in logs.

**Demo checkpoint:** one live, cited answer with the JSON trace printed underneath.

---

# P6 — Guardrails & safe degradation

**Goal:** every non-factual or unsafe path returns a safe, cited response without touching Groq.

**Depends on:** P5
**Effort estimate:** 1 day

## Files to create/modify

```text
app/guardrails.py
config/prompts.py         (refusal/coverage/PII templates)
app/trace.py
app/api.py                (wire full chain)
tests/test_guardrails.py
```

## Tasks

**P6.1 — PII detector (runs FIRST, before logging)**
- [ ] Patterns: PAN `[A-Z]{5}[0-9]{4}[A-Z]`, Aadhaar 12 digits, 10-digit mobile, email, OTP-like 4–8 digits near `otp|code|pin`, long account numbers.
- [ ] `detect_pii(text) -> bool`; `redact(text) -> str` replacing matches with `[REDACTED]`.
- [ ] No raw question is written to logs or traces from this point onward.
- [ ] Response: fixed `pii_block` message, AMC overview citation, disclaimer; `type="pii_block"`.

**P6.2 — Intent classifier**
- [ ] `classify(text) -> factual | advice_or_opinion | performance | out_of_scope`.
- [ ] Advice patterns: `should I buy|sell|hold|good investment|which is better|recommend|for my portfolio`.
- [ ] Performance patterns: `return|CAGR|best performing|how much profit|15% returns|historical performance`.
- [ ] Out-of-scope: other AMC names, unrelated topics, tax-filing advice.
- [ ] Order matters: PII check runs before classification; performance check before advice check (return questions are also advisory).

**P6.3 — Refusal templates**
- [ ] One polite facts-only sentence + one in-scope URL + disclaimer for each of `advice`, `performance`, `out_of_scope`.
- [ ] No hedged recommendation language ("it might be good", "many investors choose").
- [ ] Refusals cost zero LLM tokens — assert Groq client is not called.

**P6.4 — Clarify & coverage gap**
- [ ] Router ambiguity → `type="clarify"` with one-line candidate list; no citation required but include the AMC overview link.
- [ ] Retrieval `coverage_gap=True` or low score → `type="coverage_gap"`, one sentence, nearest in-scope URL, `Last updated` line.
- [ ] Statement-download questions not present in corpus → coverage gap path (PRD Q2).

**P6.5 — Deterministic fallback templates**
- [ ] Templates per `fact_type` built from `facts.json`, e.g.:
  `The expense ratio of {scheme} is {value} as listed on Groww.`
  `HDFC ELSS Tax Saver Fund – Direct Plan Growth has a statutory lock-in of 3 years.`
- [ ] Every template appends citation + `Last updated from sources:` and passes the P5 validator.

**P6.6 — Trace completion**
- [ ] `trace.py` builds the 5-stage object from architecture §8; per-stage latency in ms.
- [ ] `loading`: source slug + crawled_at; `chunking`: chosen chunk_id(s);
  `embedding`: model + dim; `retrieval`: k + hits + scores; `generation`: model, validation, attempts.
- [ ] For refusal paths, `generation` records `"skipped_by_guardrail"` with the reason.

**P6.7 — Error handler**
- [ ] Catch-all FastAPI exception handler returns generic message + `request_id`; never a stack trace.
- [ ] `/api/v1/trace/{request_id}` works for redacted traces (in-memory default per architecture Q4).

**P6.8 — Adversarial tests**
- [ ] 10 advice prompts → all refused.
- [ ] 5 performance prompts → all refused, no numbers in output.
- [ ] 6 PII fixtures → blocked, raw value absent from response and logs.
- [ ] 3 coverage-gap prompts → safe response with valid link.
- [ ] Assert zero Groq calls across all refusal tests.

## Verify

```powershell
pytest tests/test_guardrails.py
curl -X POST http://127.0.0.1:8000/api/v1/chat -d '{"question":"Should I buy HDFC Flexi Cap?"}' -H "Content-Type: application/json"
curl -X POST http://127.0.0.1:8000/api/v1/chat -d '{"question":"My PAN is ABCDE1234F, what is the exit load?"}' -H "Content-Type: application/json"
```

## Exit criteria

- [ ] All 24 adversarial fixtures pass; zero PII leaks; zero LLM calls on refusals.
- [ ] Every response type (answer/refusal/coverage_gap/clarify/pii_block/out_of_scope) is reachable and shaped per `AnswerOut`.
- [ ] Trace panel data present for every path.

**Demo checkpoint:** fire 4 prompts in a row — factual, advice, PII, coverage gap — and show the four distinct cards.

---

# P7 — UI

**Goal:** the polished Groww-like chat shell with citations and a visible RAG stage timeline.

**Depends on:** P6
**Effort estimate:** 1–1.5 days

## Files to create/modify

```text
web/package.json, vite.config.js, tailwind.config.js
web/index.html
web/src/App.jsx
web/src/api.js
web/src/components/ChatShell.jsx
web/src/components/MessageList.jsx
web/src/components/AnswerCard.jsx
web/src/components/CitationCard.jsx
web/src/components/RefusalCard.jsx
web/src/components/TracePanel.jsx
web/src/components/ExamplePrompts.jsx
web/src/index.css
```

## Tasks

**P7.1 — Shell & theme**
- [ ] Vite + React + Tailwind scaffold; Groww-ish palette: white surface, deep navy text, green accent, 12–16px radii.
- [ ] Full-height flex layout: header / scrollable messages / pinned composer at bottom (PRD §12).
- [ ] Header: "Groww · Mutual Fund Facts" + small "Facts-only" badge.

**P7.2 — Empty state**
- [ ] Welcome line: "Ask a factual question about HDFC Mutual Fund schemes. Answers come only from official Groww pages."
- [ ] Exactly 3 clickable example question chips (PRD UI-1/UI-2):
  1. "Expense ratio of HDFC Flexi Cap?"
  2. "What is the ELSS lock-in period?"
  3. "Minimum SIP for HDFC Mid Cap?"
- [ ] Clicking a chip sends the question immediately.

**P7.3 — Message rendering**
- [ ] User bubble right, green tint; assistant card left, white with border.
- [ ] `AnswerCard`: body text, `CitationCard`, "Last updated from sources: DD Mon YYYY", "How this answer was built" toggle.
- [ ] `CitationCard`: one distinct clickable card, page title, `target="_blank" rel="noopener noreferrer"` (PRD UI-4).
- [ ] `RefusalCard`: neutral/amber styling for `refusal | pii_block | coverage_gap | out_of_scope | clarify` — visually different from answers (UI-6).
- [ ] PII responses never render the detected value (UI-7).

**P7.4 — Trace panel**
- [ ] Collapsible panel rendering the 5 stage keys as a labelled timeline:
  Loading → Chunking → Embedding → Retrieval → Generation (UI-8).
- [ ] Show chunk IDs, scores, model names, and "skipped_by_guardrail" reasons when present.

**P7.5 — Composer & states**
- [ ] Bottom input with placeholder, send button, Enter-to-send (Shift+Enter newline), autofocus.
- [ ] Persistent disclaimer directly under the input: "Facts-only. No investment advice." (UI-3).
- [ ] Loading state (skeleton/sender dots), empty state, and error/503 setup banner.
- [ ] Progressive reveal of answer text (CSS fade) — no token streaming needed (architecture Q5).

**P7.6 — Quality & accessibility**
- [ ] Responsive down to 390px; keyboard reachable controls; focus rings.
- [ ] No CTA buttons, no "invest now", no scheme promo tiles (UI-11).
- [ ] Escape closes trace panel; `aria-expanded` on toggle.

**P7.7 — Integration**
- [ ] `web/src/api.js` points to `http://127.0.0.1:8000/api/v1/chat`, configurable via `VITE_API_BASE`.
- [ ] Handle non-200 and show a safe error card without echoing the question.

## Verify

```powershell
cd web; npm install; npm run dev
# open http://localhost:5173, test all 6 response types, resize to 390px
```

## Exit criteria

- [ ] Full chat flow works in browser for all response types.
- [ ] Every assistant card shows exactly one citation (except clarify, which shows the AMC link).
- [ ] "How this answer was built" shows all 5 stages for a live factual query.
- [ ] Persistent disclaimer visible at the composer.
- [ ] UI review sign-off against PRD §12 (PRD P7 exit criterion).

**Demo checkpoint:** screen-share the empty state → ask an example → expand trace panel → ask an advice question.

---

# P8 — Evaluation & polish

**Goal:** recorded evidence that the PRD targets are met, plus a repeatable demo script.

**Depends on:** P7
**Effort estimate:** 0.5–1 day

## Files to create/modify

```text
eval/golden_set.json
eval/run_eval.py
eval/results.csv          (generated, gitignored)
demo/demo_script.md
README.md                 (final commands + architecture links)
```

## Tasks

**P8.1 — Golden set (30 questions)**
- [ ] 18 factual: 4 schemes × ~4 fact types (expense ratio, exit load, min SIP, riskometer/benchmark, ELSS lock-in).
- [ ] 6 advice/opinion (including "which is better" and "should I sell").
- [ ] 3 PII (PAN, Aadhaar, email/phone).
- [ ] 3 coverage-gap/out-of-scope (statement download, other AMC, unrelated topic).
- [ ] Each item: `{id, question, expected_type, expected_fact, expected_scheme, expected_url, notes}`.

**P8.2 — Eval runner**
- [ ] `python -m eval.run_eval` calls `/chat` via `httpx.ASGITransport` (or live URL flag).
- [ ] Writes `eval/results.csv` with response type, answer, citation, sentence count, latency, expected fields, and a blank `human_correct` column.
- [ ] Programmatic checks: citation validity, sentence count, refusal correctness, PII leak count.
- [ ] Prints a summary table of the PRD §3 metrics.

**P8.3 — Human labeling & fixes**
- [ ] Reviewer fills `human_correct`; compute factual accuracy.
- [ ] If accuracy <90%, fix in this order: fact extraction → context prefix → router aliases → prompt → threshold (never just loosen guardrails).
- [ ] Re-run until targets met and record final CSV.

**P8.4 — Demo script**
- [ ] `demo/demo_script.md`: the 5-minute narrative — architecture slide (4 stages), live factual question, trace panel, refusal, PII block, metrics slide.
- [ ] Include fallback answers if Wi-Fi/Groq is unavailable (deterministic templates).

**P8.5 — Final sweep**
- [ ] Architecture acceptance checklist (architecture §20) all ticked.
- [ ] PRD acceptance criteria (PRD §18) all ticked.
- [ ] README setup steps verified from a clean clone/venv.
- [ ] Secrets check: no API key anywhere in tracked files.

## Verify

```powershell
python -m eval.run_eval
Get-Content eval/results.csv | Select-Object -First 5
```

## Exit criteria

- [ ] ≥90% factual accuracy; 100% citation validity; 100% refusal correctness; 0 PII leaks.
- [ ] 100% of answers ≤3 sentences with the `Last updated` line.
- [ ] `eval/results.csv` and `demo/demo_script.md` exist.
- [ ] All architecture/PRD acceptance checklists satisfied.

**Demo checkpoint:** full 5-minute run-through with the final metrics table.

---

## 3. Cross-phase checklists

### Definition of done for any phase

- [ ] Code compiles: `python -m compileall config pipeline app eval`
- [ ] Tests pass: `pytest`
- [ ] Phase-specific verify commands pass.
- [ ] Phase demo checkpoint performed and noted in the commit message.
- [ ] No hard-coded URLs, model IDs, thresholds, or secrets.

### Commit checkpoints

| Commit | Contents |
|--------|----------|
| `P0: setup` | scaffold, config, contracts, `/health` |
| `P1: loading stage` | loader, snapshots schema, allow-list tests |
| `P2: chunking stage` | chunker, boundary tests, report |
| `P3: embedding stage` | embedder, Chroma, facts.json |
| `P4: retrieval stage` | router, search, `/retrieve`, recall test |
| `P5: generation stage` | prompt, Groq client, validator, `/chat` |
| `P6: guardrails` | PII/intent/refusal/coverage/trace, adversarial suite |
| `P7: UI` | React chat shell |
| `P8: eval` | golden set, results, demo script |

### Quick command reference

| Command | Purpose |
|---------|---------|
| `python -m pipeline check` | Validate config and allow-list |
| `python -m pipeline load` | Stage 1 — Loading |
| `python -m pipeline chunk` | Stage 2 — Chunking |
| `python -m pipeline embed` | Stage 3 — Embedding |
| `python -m pipeline all` | Stages 1–3 in order |
| `python -m pipeline retrieve "question"` | Stage 4 debug (if CLI wired) |
| `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000` | API |
| `cd web; npm run dev` | UI on :5173 |
| `python -m eval.run_eval` | Golden-set evaluation |
| `pytest` | All tests |

---

## 4. Risk register by phase

| Phase | Risk | Mitigation |
|-------|------|------------|
| P0 | Groq model ID wrong (Q1) | Verify at P0; keep env-driven; template fallback |
| P1 | Groww pages JS-rendered (Q2) | Record `render_mode`; add headless fallback only if needed |
| P1 | Page structure change | Fixture-based extraction tests; fail loudly |
| P2 | Chunks too large/small | Tune `CHUNK_TOKENS`/overlap in config, not code |
| P3 | MiniLM download slow | Pre-download once; document in README |
| P4 | Weak numeric retrieval | Fact side-channel + context prefix; tune aliases |
| P5 | Model ignores ≤3 sentences | Strict validator + retry + deterministic template |
| P6 | PII regex false positives | Conservative patterns; fixed safe response either way |
| P7 | UI drifts from Groww style | PRD §12 review gate before sign-off |
| P8 | Answer accuracy <90% | Fix pipeline in the order listed in P8.3 |

---

## 5. Final acceptance run sheet

Run in this order on demo day:

1. `python -m pipeline check` → 5 URLs, verified model.
2. `python -m pipeline all` → snapshots, chunks, Chroma, facts.
3. `pytest` → all tests green.
4. Start API + UI.
5. Browser: example chip → answer + one citation + last-updated + trace panel.
6. Browser: advice prompt → amber refusal with one link, no advice.
7. Browser: PII prompt → blocked, nothing echoed.
8. Browser: statement-download prompt → coverage gap with valid link.
9. `python -m eval.run_eval` → metrics table meets PRD §3.
10. Confirm no secrets in tracked files.

---

*End of implementation.md.*
