# Groww Mutual Fund FAQ Assistant

Facts-only RAG assistant for HDFC Mutual Fund schemes listed on Groww.
Answers are grounded in exactly five public pages, cite one source, and never give investment advice.

**Docs:** [PRD.md](PRD.md) · [architecture.md](architecture.md) · [implementation.md](implementation.md) · [demo script](demo/demo_script.md)

## Status

- [x] P0 — Setup & contracts
- [x] P1 — Loading
- [x] P2 — Chunking
- [x] P3 — Embedding
- [x] P4 — Retrieval
- [x] P5 — Generation
- [x] P6 — Guardrails
- [x] P7 — UI
- [x] **P8 — Evaluation** (current)

## P0 setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"

Copy-Item .env.example .env
# GROQ_API_KEY is only needed from P5; leave it empty for P0-P4.
```

Optional dependencies are installed at their phase:

```powershell
python -m pip install -e ".[embeddings]"   # P3: MiniLM + ChromaDB
python -m pip install -e ".[llm]"          # P5: Groq SDK
```

## P0 verification

```powershell
python -m pipeline check
pytest tests/test_settings.py
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/health
```

`python -m pipeline check` must list exactly 5 allow-listed URLs. A sixth URL in
`config/sources.yaml` fails with `CorpusViolation`. With no corpus built yet,
`/health` correctly returns **503** with `run 'python -m pipeline all'`; it returns
200 once P1–P3 have produced `data/chunks.jsonl`.

## P1 verification

```powershell
python -m pipeline load
python -m pytest -q
```

Five snapshots are written to `data/raw/*.json`. Expense ratio and exit load are
extracted for all four scheme pages; any unmatched labeled fact is recorded in
`extraction_gaps` (never guessed). Only the five allow-listed URLs are requested —
no internal links are followed, redirects are rejected, and `robots.txt` is honoured.

## P2 verification

```powershell
python -m pipeline chunk
Get-Content data/chunks.jsonl -TotalCount 3
Get-Content data/chunk_report.json
python -m pytest -q
```

`data/chunks.jsonl` currently holds **21 chunks** across the five snapshots
(mean **265.3** tokens, min 140, max 350), inside the PRD's 250–400 range.
Sections shorter than `MIN_SECTION_TOKENS=150` are skipped unless they contain a
labeled fact value, and chunks under `MIN_CHUNK_TOKENS=80` are dropped. This
removes bare headings, navigation lists and glossary fragments while keeping
substantive fact/list sections intact.

Token counts use a deterministic regex tokenizer rather than the MiniLM tokenizer
(P2.2 allows a documented alternative; the heavy model is deferred to P3).
Rerunning `python -m pipeline chunk` produces byte-identical `chunks.jsonl`, and
the report asserts no cross-scheme chunks, no cross-heading chunks, unique IDs,
budget compliance and the mean-token range.

## P3 verification

```powershell
python -m pipeline embed
python -m pytest -q
```

`all-MiniLM-L6-v2` (384-d, L2-normalized) embeds `scheme — heading\ntext` into the
persistent Chroma collection with cosine distance. Stored documents stay unprefixed.
The collection is rebuilt when the config hash changes; `data/facts.json` holds the
labeled fact side-channel. Live run: **21 vectors**, **25 facts**.

## P4 verification

```powershell
python -m pipeline retrieve "Expense ratio of HDFC Flexi Cap?"
python -m pipeline retrieve "ELSS lock-in?"
```

Queries are parsed into scheme/fact slots; ambiguous multi-scheme queries are flagged
instead of guessed. Chroma filters by scheme and fact type, a labeled fact is prepended
at score 1.0 when both slots resolve, and weak hits fall below `similarity_threshold`.
Live runs returned `Expense Ratio: 0.74%` and `Lock In: 3 years` with one allow-listed
Groww URL each.

## P5 verification

```powershell
python -m pytest -q
# with a GROQ_API_KEY in .env:
curl -X POST http://127.0.0.1:8000/api/v1/chat -H "Content-Type: application/json" `
  -d '{"question":"What is the expense ratio of HDFC Flexi Cap?"}'
```

Answers use a grounded prompt, strict 5-check validation, one retry and a
deterministic template fallback built from `facts.json`. Without a Groq key the
fallback still returns a valid cited answer (≤3 sentences, one allow-listed URL,
`Last updated from sources:` line). Unit tests mock Groq, so no key is needed.

## P6 verification

```powershell
python -m pytest tests/test_guardrails.py
python -m pytest -q
curl -X POST http://127.0.0.1:8000/api/v1/chat -H "Content-Type: application/json" `
  -d '{"question":"Should I buy HDFC Flexi Cap?"}'
curl -X POST http://127.0.0.1:8000/api/v1/chat -H "Content-Type: application/json" `
  -d '{"question":"My PAN is ABCDE1234F, what is the exit load?"}'
```

The chain order is PII → intent → router ambiguity → coverage gap → generation.
Refusals, clarifications and coverage gaps are built locally with **zero Groq calls**
and carry a citation plus `Last updated from sources:`. PII is detected before any
logging; questions containing identifiers are never stored in traces. Every response
has a `request_id` whose five-stage trace can be read at
`GET /api/v1/trace/{request_id}`. All 24 adversarial fixtures pass with no PII leaks.

## P7 verification

```powershell
# Terminal 1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Terminal 2
cd web
npm.cmd install
npm.cmd run dev
```

Open <http://127.0.0.1:5173>. The shell has three example chips, a pinned composer
with the persistent “Facts-only. No investment advice.” line, one citation card per
answer, an amber refusal card for `refusal | pii_block | coverage_gap | out_of_scope |
clarify`, and a five-stage “How this answer was built” timeline. PII is redacted in
the user bubble as well as the response. `VITE_API_BASE` overrides the API origin.

Verified in-browser: factual answer (0.74%), trace panel with all five stages,
advice refusal, PII block with no PAN echo, and no horizontal overflow at 390px.

## P8 verification

```powershell
python -m eval.run_eval
python -m pytest -q
```

The 30-question golden set (`eval/golden_set.json`) covers 18 factual, 6 advice,
3 PII and 3 coverage/out-of-scope prompts. `eval/run_eval.py` drives the app with
`httpx.ASGITransport` by default (or `--live http://127.0.0.1:8000`) and writes
`eval/results.csv` with a blank `human_correct` column for review.

Final recorded metrics: factual accuracy (programmatic) **100%**, citation
validity **100%**, refusal correctness **100%**, answer discipline **100%**, PII
leaks **0**. The full five-minute walkthrough, including no-Groq fallback copy,
is in [demo/demo_script.md](demo/demo_script.md).

## Acceptance checklist

Verified against [architecture.md §20](architecture.md#20-architectural-acceptance-checklist)
and [PRD.md §18](PRD.md#18-acceptance-criteria-definition-of-done): five URLs
load and a sixth is rejected; each stage has a CLI entry point; only `pipeline/`
talks to Groww; no PII appears in logs, traces, vectors or Groq payloads; every
response has exactly one allow-listed URL; refusals never reach the LLM; the UI
timeline shows all five stages; golden-set targets are met.

## Secrets check

`.env` is gitignored and holds the only `GROQ_API_KEY`. No key literal appears in
tracked source, config, tests, UI code or demo material. The model ID is an
env-driven default in `config/settings.py`, not a credential.

## Model note

`GROQ_MODEL=qwen/qwen3.8-27b` was verified on 2026-11-29 against
<https://console.groq.com/docs/model/qwen/qwen3.8-27b.md> (Preview, valid ID).
It is configured via `.env` only, never hard-coded.

## Phase commands (as phases land)

| Command | Phase |
|---------|-------|
| `python -m pipeline check` | P0 |
| `python -m pipeline load` | P1 |
| `python -m pipeline chunk` | P2 |
| `python -m pipeline embed` | P3 |
| `python -m pipeline all` | P1–P3 |
| `python -m pipeline retrieve "question"` | P4 |
| `python -m pipeline generate "question"` | P5 |
| `python -m uvicorn app.main:app --reload` | P5–P7 |
| `npm.cmd run dev` (in `web/`) | P7 |
| `python -m eval.run_eval` | P8 |

## Deployment (Vercel)

The full local stack (ChromaDB + sentence-transformers) is too large for a
Vercel function. The hosted app therefore uses a compact derived snapshot:

```powershell
python -m pipeline all
python -m deploy.build_knowledge   # writes api/knowledge.js from data/facts.json
```

`api/chat.js` reuses the same generated facts, allow-list, guardrail patterns
and Groq prompt. Vector search is replaced by an exact fact lookup, so every
answer still has one allow-listed citation and an update line. `vercel.json`
builds `web/` and rewrites `/api/v1/chat` to the function; production frontend
builds call that same-origin path.

Set `GROQ_API_KEY` (and optionally `GROQ_MODEL`) as Vercel project environment
variables, never in the repository. Without a key the endpoint uses the
deterministic template answer. `GITHUB_TOKEN` and `VERCEL_TOKEN` in local `.env`
are deployment credentials only and are never read by the app.
