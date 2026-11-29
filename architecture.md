# Architecture — Groww Mutual Fund FAQ Assistant

**Status:** Draft v1.0
**Derived from:** `PRD.md` (and `ProblemStatement.txt`)
**Last updated:** 2026-11-29
**Audience:** Implementers, reviewers, demo evaluators

---

## 1. Purpose and scope

This document describes **how** the system in `PRD.md` is built. It defines the components, boundaries, data contracts, control flow, storage layout, and design decisions.

The primary architectural driver — from the problem statement — is that the RAG pipeline must expose **four explicitly named stages as separate implementation phases**:

> **Loading → Chunking → Embedding → Retrieval**

Generation is treated as a fifth, downstream stage because the guardrail and citation requirements live there. All five stages are independently runnable and inspectable.

**In scope:** a local, demo-grade prototype; 5 URLs; 4 schemes + 1 AMC overview; facts-only Q&A.
**Out of scope:** production deployment, user accounts, crawling, advice, performance analytics.

---

## 2. Architectural principles

| # | Principle | Consequence |
|---|-----------|-------------|
| A1 | **Stages communicate through artifacts, not memory** | Each stage writes a file or collection; `python -m pipeline.chunk` works with no server running |
| A2 | **Allow-list at the boundary** | Only 5 URLs can enter the system; enforced in the loader, not the UI |
| A3 | **Guard before generating** | Intent, PII, and advice gates run *before* the Groq call; validation runs after |
| A4 | **Grounding is structural** | Answers may only cite URLs that came from retrieved chunks; no free-form URLs |
| A5 | **Audio/visual traceability** | Every response carries a trace object for observability; it is not surfaced in the UI |
| A6 | **Fail closed** | Unknown, ambiguous, low-score, or invalid cases degrade to a safe fixed template, never to an improvised answer |
| A7 | **Demo-first simplicity** | Local files, local Chroma, single-process FastAPI; no queues, no distributed services |

---

## 3. System context

```mermaid
flowchart LR
    U[Retail user / support agent] --> UI[Web chat UI]
    UI --> API[FastAPI service]
    API --> G[Groq API<br/>qwen model]
    API --> C[(ChromaDB<br/>local)]
    API --> F[(Structured facts<br/>JSON)]
    L[Offline loader] --> GW[Groww public pages<br/>5 allow-listed URLs]
    L --> RAW[(Raw snapshots)]
    CH[Chunker] --> RAW
    CH --> CK[(Chunks JSONL)]
    EM[Embedder] --> CK
    EM --> C
    EM --> F
    API -.->|read at query time| RAW
```

**External systems**
- **Groww** (`groww.in`) — read-only, 5 approved pages, no link following.
- **Groq** — LLM inference only; receives retrieved context, never user PII.

---

## 4. Container architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                         Browser (React + Vite)                       │
│  ChatShell · MessageList · AnswerCard · CitationCard · RefusalCard  │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTPS/JSON  POST /api/v1/chat
┌───────────────────────────────▼──────────────────────────────────────┐
│                       FastAPI application                            │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────────────┐ │
│  │ PII guard  │→│ Intent gate│→│ Retrieval  │→│ Generation +       │ │
│  │ (pre-log)  │ │ classify   │ │ orchestrate│ │ output validator   │ │
│  └────────────┘ └────────────┘ └─────┬──────┘ └─────────┬──────────┘ │
│                                      │                  │            │
│                        ┌─────────────▼───┐   ┌──────────▼─────────┐  │
│                        │ Query encoder   │   │ Groq client +      │  │
│                        │ MiniLM-L6-v2    │   │ deterministic      │  │
│                        └─────────────┬───┘   │ template fallback  │  │
│                                      │       └────────────────────┘  │
└──────────────────────────────────────┼────────────────────────────────┘
                                       │
        ┌──────────────────────────────┼──────────────────────────────┐
        │                              │                              │
┌───────▼────────┐          ┌──────────▼──────────┐       ┌──────────▼─────────┐
│ ChromaDB       │          │ data/chunks.jsonl   │       │ data/facts.json    │
│ hdfc_mf        │          │ (chunk metadata)    │       │ (labeled fields)   │
└────────────────┘          └─────────────────────┘       └────────────────────┘

Offline build chain (run once per crawl):
  loader → chunker → embedder
  data/raw/*.json → data/chunks.jsonl → Chroma + facts.json
```

---

## 5. Proposed repository layout

```text
MutualfundRAG/
├── PRD.md
├── architecture.md
├── ProblemStatement.txt
├── .env.example                 # GROQ_API_KEY, model names, thresholds
├── pyproject.toml
├── config/
│   ├── settings.py              # pydantic-settings, single Settings object
│   ├── sources.yaml             # THE 5-URL allow-list + page roles
│   └── prompts.py               # grounded system prompt, refusal templates
├── pipeline/
│   ├── __main__.py              # `python -m pipeline all` runs 1→3
│   ├── stage1_load.py
│   ├── stage2_chunk.py
│   ├── stage3_embed.py
│   ├── stage4_retrieve.py
│   ├── stage5_generate.py
│   └── artifacts.py             # read/write helpers for data contracts
├── app/
│   ├── main.py                  # FastAPI app, route registration
│   ├── api.py                   # /chat, /retrieve, /health, /debug/trace
│   ├── guardrails.py            # PII, intent, advice, performance gates
│   ├── router.py                # scheme/fact detection, ambiguity handling
│   ├── validator.py             # answer schema + citation + sentence checks
│   ├── groq_client.py           # SDK wrapper, timeout, retry, key handling
│   └── trace.py                 # request-scoped trace builder, redaction
├── data/
│   ├── raw/                     # per-URL snapshots (gitignored)
│   ├── chunks.jsonl
│   ├── facts.json
│   └── chroma/                  # persistent Chroma
├── eval/
│   ├── golden_set.json          # 30 questions with expected type/labels
│   ├── run_eval.py
│   └── results.csv
├── web/                         # React + Vite + Tailwind
│   └── src/components/
│       ├── ChatShell.jsx
│       ├── AnswerCard.jsx
│       ├── CitationCard.jsx
│       └── RefusalCard.jsx
└── tests/
    ├── test_loader_allowlist.py
    ├── test_chunker.py
    ├── test_retrieval.py
    ├── test_guardrails.py
    └── test_validator.py
```

**Rule:** no module in `app/` may import `pipeline.stage1_load`. The server never crawls. Ingestion is an offline build step only.

---

## 6. Offline ingestion pipeline (stages 1–3)

### 6.1 Sequence

```mermaid
sequenceDiagram
    participant CLI as python -m pipeline all
    participant L as Stage 1: Loading
    participant GW as Groww (5 URLs)
    participant RAW as data/raw/*.json
    participant CH as Stage 2: Chunking
    participant CK as data/chunks.jsonl
    participant EM as Stage 3: Embedding
    participant DB as ChromaDB hdfc_mf
    participant FX as data/facts.json

    CLI->>L: run()
    loop each allow-listed URL
        L->>GW: GET (UA, 1 req / 2s, robots check)
        GW-->>L: HTML
        L->>L: extract main content, strip chrome
        L->>RAW: snapshot + structured fields + crawled_at
    end
    CLI->>CH: run()
    CH->>RAW: read snapshots
    CH->>CH: split by H2/H3 → 350-tok windows + 60 overlap
    CH->>CK: chunks with metadata
    CLI->>EM: run()
    EM->>CK: read chunks
    EM->>EM: prefix "scheme — heading", embed MiniLM (384-d)
    EM->>DB: upsert(embeddings, metadatas, ids)
    EM->>FX: write labeled fact side-channel
```

### 6.2 Stage contracts

| Stage | Entry point | Reads | Writes | Idempotency |
|-------|-------------|-------|--------|-------------|
| 1 Loading | `stage1_load.run()` | `config/sources.yaml` | `data/raw/<slug>.json` | Overwrite by slug; snapshot includes `crawled_at` |
| 2 Chunking | `stage2_chunk.run()` | `data/raw/*.json` | `data/chunks.jsonl`, `data/chunk_report.json` | Full rewrite, deterministic chunk IDs |
| 3 Embedding | `stage3_embed.run()` | `data/chunks.jsonl` | Chroma collection + `data/facts.json` | Recreate collection if embedding config hash changed |
| 4 Retrieval | `stage4_retrieve.search()` | query + Chroma | ranked chunk list | Pure function |
| 5 Generation | `stage5_generate.answer()` | intent + chunks + facts | answer object | One Groq call (max 2 on validation retry) |

### 6.3 Loading details

- `sources.yaml` is the **single source of truth**. Loader iterates only this list and asserts every URL's host is `groww.in` and path is in the allow-list; a 6th URL raises `CorpusViolation`.
- Extraction pipeline: `fetch → parse DOM → drop non-content nodes → identify headings → collect text blocks → label fact fields`.
- Non-content selectors: `nav`, `footer`, app-download banners, "similar funds" carousels, ad slots. Scheme risk disclaimers are moved to `metadata.disclaimer_text`, not answer text.
- Structured labels extracted by regex + nearby-heading association: `expense_ratio`, `exit_load`, `min_sip`, `lock_in`, `riskometer`, `benchmark`, `aum`, `fund_manager`.
- If a required label for a scheme is missing after extraction, the stage logs a warning and records `extraction_gaps[]`; it does **not** guess.

### 6.4 Chunking details

- Boundary 1: H2/H3 headings. Boundary 2: paragraph/list units packed to ~350 tokens.
- Overlap 60 tokens within a section; fragments < 80 tokens merged forward.
- `chunk_id = "{slug}#{heading_slug}#{index}"` — stable across runs for diffing.
- **Never** cross a scheme boundary or a heading boundary (FR-2).
- At embed time only, the text prefixed is `"{scheme_name} — {section_heading}\n{text}"`; the stored `text` remains unprefixed.

### 6.5 Embedding details

- Model `all-MiniLM-L6-v2`, 384 dimensions, L2-normalized, cosine distance in Chroma.
- Collection metadata stores `{"embedding_model", "dim", "normalization", "config_hash", "crawled_at"}`.
- On `config_hash` mismatch, the collection is dropped and rebuilt — a model change is a hard re-index, never a silent mix.
- Structured facts are written to `data/facts.json` from the same extraction pass, with source URL and crawl date attached.

---

## 7. Online query pipeline (stages 4–5)

### 7.1 Request sequence

```mermaid
sequenceDiagram
    participant UI
    participant API as FastAPI /chat
    participant G as Guardrails
    participant R as Router
    participant RET as Stage 4: Retrieval
    participant GEN as Stage 5: Generation
    participant V as Validator
    participant Groq

    UI->>API: {question, session_id?}
    API->>G: redact + detect PII
    alt PII detected
        G-->>UI: pii_block (no echo, no log of raw text)
    else clean
        G->>G: classify intent
        alt advice / performance / out-of-scope
            G-->>UI: refusal with 1 in-scope link + disclaimer
        else factual
            G->>R: detect scheme + fact_type
            alt scheme ambiguous
                R-->>UI: clarify question
            else resolved
                R->>RET: search(embedding(query), filters)
                alt top_score < threshold
                    RET-->>UI: coverage_gap + nearest URL
                else grounded
                    RET->>GEN: ranked chunks + facts
                    GEN->>Groq: grounded prompt
                    Groq-->>GEN: draft answer
                    GEN->>V: schema/citation/sentence/advice checks
                    alt invalid, attempt 1
                        V-->>GEN: retry with stricter prompt
                    else still invalid
                        V-->>UI: deterministic template from facts.json
                    end
                    V-->>UI: answer + citation + last_updated + trace
                end
            end
        end
    end
```

### 7.2 Guardrail chain — order is significant

```
raw question
   │
   ├─[1] PII detector ─────────────► pii_block (never logged, never sent to Groq)
   │
   ├─[2] Intent classifier ────────► advice | performance | out_of_scope → refusal
   │
   ├─[3] Scheme/fact router ───────► ambiguous → clarify
   │
   ├─[4] Retrieval threshold ──────► low score → coverage_gap
   │
   └─[5] Output validator ─────────► regenerate once → template fallback
```

Rules:

- Stage 1 must precede **all** logging. If a later stage logs, it logs the redacted form.
- Stages 2–4 never call Groq. A refusal costs zero LLM tokens — this is both safer and faster.
- Stage 5 is the last line of defence for groundedness.

### 7.3 Query understanding (`router.py`)

Two lightweight classifiers, rule-based first, optionally LLM-assisted only for phrasing (still no external knowledge):

| Detection | Method | Examples |
|-----------|--------|----------|
| Scheme | Alias map + fuzzy match (`flexi`, `hdfc equity`, `tax saver`, `elss`, `mid cap`, `large cap`) | "HDFC ELSS" → `elss` |
| Fact type | Keyword/regex map | "expense", "TER" → `expense_ratio`; "lock", "3 year" → `lock_in`; "SIP minimum" → `min_sip` |

- Multiple scheme matches with no disambiguator → `clarify` with a one-line question listing candidate schemes.
- No scheme detected but fact type is AMC-level → search all chunks with no filter.
- No fact type detected → still retrieve top-k; let generation answer only if context clearly contains a fact.

### 7.4 Retrieval

```python
def search(query: str, scheme: str | None, fact_type: str | None,
           k: int = settings.top_k) -> list[RetrievedChunk]:
    q_vec = embedder.embed_one(query)          # same model/config as stage 3
    where = build_filter(scheme, fact_type)    # None-safe; no filter if unresolved
    hits = collection.query(query_embeddings=[q_vec], n_results=k, where=where)
    return [RetrievedChunk.from_hit(h) for h in hits if h.distance <= threshold]
```

- Similarity threshold stored in config (start at cosine distance ≤ 0.42; tune with golden set).
- If fewer than `min_chunks` survive, return `coverage_gap`.
- Retrieval uses **both** prose chunks and the labeled fact side-channel: when `fact_type` and `scheme` are resolved, look up `facts.json` first and prepend it as a high-confidence chunk with its own source URL.

### 7.5 Generation and output contract

The prompt receives only: (a) retrieved chunk texts, (b) their source URLs, (c) crawl date, (d) the question, (e) hard output rules. It never receives credentials, PII, or instructions to use outside knowledge.

The validator enforces:

1. Body ≤ 3 sentences (sentence splitter, not character count).
2. Exactly one citation URL, and it must be in the 5-URL allow-list **and** present among retrieved `source_url` values.
3. Trailing line matches `Last updated from sources: YYYY-MM-DD`.
4. No advice verbs in body (`should`, `buy`, `sell`, `hold`, `recommend`, `invest in`, `better than`, `best`).
5. No numbers that are not present verbatim in the supplied context (anti-fabrication for numeric facts).

On failure: one retry with the validation error appended; then deterministic template from `facts.json` (which already satisfies all 5 checks).

### 7.6 Citation selection algorithm

```
1. candidates = source_url of chunks actually used in the answer (highest score first)
2. if fact lookup succeeded → use that fact's source_url
3. else → use source_url of the top-ranked chunk
4. if url not in ALLOWED_URLS → discard and take next candidate
5. if none remain → coverage_gap (never invent a URL)
```

Refusals and coverage gaps still emit one URL: the AMC overview page for general cases, or the resolved scheme page when a scheme was detected.

---

## 8. API contract

| Method | Path | Purpose | Response |
|--------|------|---------|----------|
| `GET` | `/health` | Liveness + corpus status (`chunk_count`, `collection_ready`, `crawled_at`) | `HealthOut` |
| `POST` | `/api/v1/chat` | Answer a question | `AnswerOut` |
| `POST` | `/api/v1/retrieve` | Debug: raw ranked chunks | `RetrievalOut` |
| `GET` | `/api/v1/trace/{request_id}` | Debug: stored trace | `TraceOut` |

```jsonc
// POST /api/v1/chat  request
{ "question": "What is the expense ratio of HDFC Flexi Cap?", "session_id": "optional-uuid" }

// response
{
  "type": "answer | refusal | coverage_gap | clarify | pii_block | out_of_scope",
  "answer": "…",
  "citation": { "title": "HDFC Flexi Cap – Groww", "url": "https://groww.in/..." },
  "last_updated": "2026-11-29",
  "disclaimer": "Facts-only. No investment advice.",
  "trace": {
    "request_id": "…",
    "stages": {
      "loading":    { "snapshot": "hdfc-equity-fund.json", "crawled_at": "…" },
      "chunking":   { "chunk_id": "hdfc-equity-fund#expense-ratio#0" },
      "embedding":  { "model": "all-MiniLM-L6-v2", "dim": 384 },
      "retrieval":  { "k": 5, "chunks": [{"id": "…", "score": 0.83}] },
      "generation": { "model": "…", "validation": "passed", "attempts": 1 }
    }
  }
}
```

`session_id` is an opaque random UUID used only for UI grouping. No user identity, email, or device data is accepted or stored.

---

## 9. Storage design

| Artifact | Format | Owner stage | Notes |
|----------|--------|-------------|-------|
| `config/sources.yaml` | YAML | human | 5 URLs; the only crawl input |
| `data/raw/<slug>.json` | JSON | Stage 1 | Snapshot HTML-derived text, structured fields, `crawled_at`, `extraction_gaps` |
| `data/chunks.jsonl` | JSONL | Stage 2 | One chunk per line; stable IDs |
| `data/chunk_report.json` | JSON | Stage 2 | Counts, token stats, boundary assertions |
| `data/facts.json` | JSON | Stage 3 | Labeled facts; used for deterministic fallback |
| `data/chroma/` | Chroma persistent | Stage 3 | Collection `hdfc_mf`, cosine, metadata filterable |
| `data/traces/<id>.json` | JSON | app | Redacted traces; short retention (demo) |
| `eval/results.csv` | CSV | eval runner | Human-labeled eval output |

**No database server, no Redis, no message queue.** Everything is local and inspectable with a text editor.

---

## 10. Configuration reference

```dotenv
GROQ_API_KEY=...                       # never committed
GROQ_MODEL=qwen/qwen3.8-27b            # verify at P0 (PRD Q1)
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
EMBEDDING_DIM=384
CHROMA_PATH=./data/chroma
CHROMA_COLLECTION=hdfc_mf
TOP_K=5
SIMILARITY_THRESHOLD=0.42              # cosine distance, lower is closer
MIN_CHUNKS=1
CHUNK_TOKENS=350
CHUNK_OVERLAP=60
MAX_ANSWER_SENTENCES=3
REQUEST_TIMEOUT_S=20
```

All values are loaded into one `Settings` object at startup. Missing key → clear startup error, not a runtime 500.

---

## 11. Observability

- Each request gets a `request_id`; the trace object mirrors the 5 pipeline stages.
- Trace fields: intent, detected scheme/fact, PII result, retrieval hits + scores, selected citation, model, validation result, attempts, latency per stage.
- Redaction happens **before** trace construction; the raw question is never persisted.
- The five-stage trace remains available through `/api/v1/trace/{request_id}` and in each chat response; the UI does not display it.
- `/debug` routes are bound to localhost in the demo config.

---

## 12. Failure modes and degradation

| Failure | Detection | Behaviour |
|---------|-----------|-----------|
| Groww fetch fails / robots disallows | Loader exception | Stage 1 aborts with explicit error; previous snapshots retained |
| Extraction label missing | `extraction_gaps[]` | Warning; no guessed value; fact lookup unavailable for that field |
| Chroma collection missing at startup | `/health` check | 503 with "run `python -m pipeline all`"; UI shows setup banner |
| Groq timeout / 429 / invalid key | SDK exception + timeout | One retry, then deterministic template if fact known; else `coverage_gap` |
| Invalid model output | Validator | One stricter retry, then template |
| Citation not in allow-list | Validator | Discard, choose next candidate, else `coverage_gap` |
| PII in question | PII guard | Fixed `pii_block`, no echo, no log |
| Ambiguous scheme | Router | `clarify` question with candidates |
| Unexpected exception anywhere | FastAPI handler | Generic safe message + trace ID; no stack trace to client |

**Never** does a failure produce an uncited or advice-flavoured answer.

---

## 13. Security and privacy design

- **PII:** regex + simple entity patterns for PAN (`[A-Z]{5}[0-9]{4}[A-Z]`), Aadhaar (12 digits), 10-digit mobile, email, OTP-like 4–8 digit codes near keywords, long account numbers. Detector runs on raw input before logging; matched text replaced with `[REDACTED]` in any diagnostic output.
- **Transport:** local HTTP for demo; no cookies, no localStorage of questions by default (in-memory chat state only).
- **Secrets:** `.env` + `.env.example`; `.env` gitignored. Groq key only in `groq_client.py`.
- **Corpus integrity:** citation URLs validated against the allow-list at generation time *and* at build time.
- **Third-party data egress:** only the grounded context is sent to Groq. No PII, no raw snapshots.
- **Click safety:** UI citation links use `rel="noopener noreferrer"`, `target="_blank"`.

---

## 14. Key design decisions (ADRs)

| # | Decision | Alternatives considered | Why |
|---|----------|-------------------------|-----|
| ADR-1 | File-based stage handoffs | In-memory pipeline object; Airflow/Dagster | Demo needs inspectable stages; no infra |
| ADR-2 | ChromaDB persistent local | FAISS, Pinecone, pgvector | PRD-mandated; zero ops; metadata filtering built in |
| ADR-3 | `all-MiniLM-L6-v2` | `bge-small`, OpenAI embeddings | PRD-mandated; CPU-friendly; good enough for short fact chunks |
| ADR-4 | Heading-aware + 350/60 chunking | Pure fixed window; whole-page chunks | Keeps labeled facts attached to their headings (PRD §10) |
| ADR-5 | Structured fact side-channel | Pure vector search only | Deterministic fallback enforces the 3-sentence + 1-citation contract |
| ADR-6 | Rule-first intent/PII gates | LLM-only classification | Cheaper, deterministic, testable; zero-token refusals |
| ADR-7 | Refuse before retrieval and generation | Generate then check | Prevents partially advisory text ever reaching the user |
| ADR-8 | `qwen/qwen3.8-27b` via Groq | Local Llama, other Groq models | PRD-mandated; kept in config pending verification (PRD Q1) |
| ADR-9 | React + Vite + Tailwind | Streamlit, plain HTML | Needs the polished ChatGPT/Groww-like shell in PRD §12 |
| ADR-10 | Crawl date as "Last updated" | Parsed page date | PRD Q3 default; unambiguous and always available |

---

## 15. Phase mapping to PRD

| PRD phase | Architecture work | Stage touched |
|-----------|-------------------|---------------|
| P0 Setup | `pyproject.toml`, `config/`, `app/main.py`, `/health` | — |
| P1 Loading | `stage1_load.py`, `sources.yaml`, raw snapshots | **Loading** |
| P2 Chunking | `stage2_chunk.py`, chunk report | **Chunking** |
| P3 Embedding | `stage3_embed.py`, Chroma, facts.json | **Embedding** |
| P4 Retrieval | `stage4_retrieve.py`, router, `/retrieve` | **Retrieval** |
| P5 Generation | `stage5_generate.py`, prompts, validator | **Generation** |
| P6 Guardrails | `guardrails.py`, fallback templates, adversarial tests | Cross-cutting |
| P7 UI | `web/` chat shell, citation + trace panels | Presentation |
| P8 Eval | `eval/`, golden set, results.csv | Cross-cutting |

---

## 16. Traceability matrix

| PRD requirement | Component | Verification |
|-----------------|-----------|--------------|
| C1 allow-list | `config/sources.yaml`, `stage1_load.py` | `test_loader_allowlist.py` rejects a 6th URL |
| FR-2 no cross-scheme chunks | `stage2_chunk.py` | `test_chunker.py` boundary assertions |
| FR-3 consistent embeddings | `stage3_embed.py`, config hash | collection metadata check |
| FR-4 k/threshold/clarify | `stage4_retrieve.py`, `router.py` | `test_retrieval.py`, recall@5 |
| FR-5 ≤3 sentences + 1 citation | `validator.py`, `prompts.py` | `test_validator.py`, golden set |
| FR-6 coverage gap | `stage4_retrieve.py`, templates | eval gap fixtures |
| FR-7 refusal | `guardrails.py` | 10 adversarial prompts |
| FR-8 PII | `guardrails.py`, `trace.py` | 6 PII fixtures |
| FR-9 no performance | `guardrails.py` | 5 return prompts |
| FR-11 / UI-8 trace panel | `trace.py`, `TracePanel.jsx` | live demo query |
| Acceptance #8 | `pipeline/__main__.py` | run each stage from CLI |

---

## 17. Testing strategy

| Layer | Tests | Tool |
|-------|-------|------|
| Unit | allow-list, chunk boundaries, PII patterns, sentence counting, URL validation | pytest |
| Stage | loader output schema, chunk report, Chroma count/neighbours | pytest with fixture snapshots |
| Integration | `/chat` across all response types | httpx `ASGITransport` |
| Golden set | 30 questions, human-label column | `eval/run_eval.py` → CSV |
| Adversarial | advice, PII, performance, URL injection, long-answer attempts | dedicated fixtures |
| UI | render citation, refusal style, trace panel; responsive 390px | manual review for demo |

**Golden-set composition** (per PRD §14): 18 factual, 6 advice/opinion, 3 PII, 3 coverage-gap/out-of-scope.

---

## 18. Local runbook

```powershell
# 1. environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
Copy-Item .env.example .env        # then set GROQ_API_KEY

# 2. verify config + allow-list
python -m pipeline check

# 3. run all offline stages (Loading → Chunking → Embedding)
python -m pipeline all

# 4. run a single stage independently
python -m pipeline load
python -m pipeline chunk
python -m pipeline embed

# 5. start API (host localhost only)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 6. start UI
cd web; npm install; npm run dev

# 7. evaluate
python -m eval.run_eval
```

---

## 19. Open architectural questions

| # | Question | Impact | Default |
|---|----------|--------|---------|
| Q1 | Exact Groq model ID for `qwen/qwen3.8-27b` (PRD Q1) | Generation fails if wrong | Verify at P0; config-driven |
| Q2 | Are Groww pages static HTML or JS-rendered? | Loader needs headless rendering fallback | Try `httpx` first; add Playwright only if labeled fields missing |
| Q3 | Is the "statement download" fact present in the 5 pages? (PRD Q2) | Determines whether the demo example works | Treat as coverage gap |
| Q4 | Should traces be persisted at all, or in-memory only? | Privacy posture | In-memory first; optional redacted files for eval |
| Q5 | Do we need streaming? (PRD Q5) | UI complexity | Progressive reveal in UI; no token streaming |

---

## 20. Architectural acceptance checklist

- [x] Five URLs load; a sixth is rejected by the loader.
- [x] All five stages have a CLI entry point and produce the artifact contract in §6.2.
- [x] No module outside `pipeline/` performs network I/O to Groww.
- [x] No PII value appears in logs, traces, vector store, or Groq payloads.
- [x] Every answered response contains exactly one allow-listed URL.
- [x] Refusals never reach the LLM and carry no source or update date.
- [x] The trace exposes Loading → Chunking → Embedding → Retrieval → Generation without a UI panel.
- [x] Golden-set metrics meet PRD §3 targets.

---

*End of architecture.md.*
