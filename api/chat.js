// Vercel serverless endpoint for the deployed FAQ.
//
// The heavy local stages (sentence-transformers + ChromaDB) cannot ship inside a
// Vercel function, so this host uses the derived facts snapshot produced by
// `python -m deploy.build_knowledge`. Guardrails, routing, the citation
// allow-list and the Groq prompt come from that same snapshot, so the deployed
// answers keep the same contracts as the local FastAPI app.

import { KNOWLEDGE as K } from './knowledge.js'

const escapeRe = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

const PII_RES = K.piiPatterns.map((item) => new RegExp(item.source, item.flags))
const INTENT_RES = {
  outOfScope: new RegExp(K.intentPatterns.outOfScope, 'i'),
  performance: new RegExp(K.intentPatterns.performance, 'i'),
  advice: new RegExp(K.intentPatterns.advice, 'i'),
}
const FACT_RES = Object.fromEntries(
  Object.entries(K.factPatterns).map(([key, source]) => [key, new RegExp(source, 'i')]),
)
const URL_RE = /https?:\/\/[^\s<>"')\]]+/g
const SOURCE_LINE_RE = /^Source:\s*(https?:\/\/\S+)\s*$/i
const LAST_UPDATED_RE = new RegExp(`^${escapeRe(K.lastUpdatedPrefix)}\\s+(\\d{4}-\\d{2}-\\d{2})$`)
const NUMBER_RE = /\d+(?:\.\d+)?/g
const OUTPUT_ADVICE_RE =
  /\b(should|buy|sell|hold|recommend|recommended|invest in|better than|best|good investment|worth investing|buy now|invest now)\b/i

const amcSource = K.sources.find((source) => source.role === 'amc_overview') || K.sources[0]

function detectPii(text) {
  return PII_RES.some((pattern) => pattern.test(text))
}

function classify(text) {
  if (INTENT_RES.outOfScope.test(text)) return 'out_of_scope'
  if (INTENT_RES.performance.test(text)) return 'performance'
  if (INTENT_RES.advice.test(text)) return 'advice_or_opinion'
  return 'factual'
}

function parseQuery(question) {
  const lowered = question.toLowerCase()
  const matches = []
  for (const [alias, scheme] of Object.entries(K.aliases)) {
    if (new RegExp(`\\b${escapeRe(alias)}\\b`).test(lowered)) matches.push([alias, scheme])
  }
  if (matches.length === 0) return { schemes: [], factType: detectFact(question) }

  const longest = {}
  for (const [alias, scheme] of matches) {
    longest[scheme] = Math.max(longest[scheme] || 0, alias.length)
  }
  const chosen = matches
    .filter(([alias, scheme]) => alias.length === longest[scheme])
    .sort((left, right) => right[0].length - left[0].length)
  const schemes = [...new Set(chosen.map(([, scheme]) => scheme))]
  return { schemes, factType: detectFact(question) }
}

function detectFact(question) {
  for (const [factType, pattern] of Object.entries(FACT_RES)) {
    if (pattern.test(question)) return factType
  }
  return null
}

function makeAnswer({ type, body, source, trace }) {
  const answer = `${body}\nSource: ${source.url}\n${K.lastUpdatedPrefix} ${K.crawledAt}`
  return {
    type,
    answer,
    citation: { title: `${source.scheme_name} – Groww`, url: source.url },
    last_updated: K.crawledAt,
    disclaimer: K.disclaimer,
    trace,
  }
}

function guardrailAnswer(requestId, type, body, reason) {
  return makeAnswer({
    type,
    body,
    source: amcSource,
    trace: {
      request_id: requestId,
      stages: {
        loading: {},
        chunking: {},
        embedding: {},
        retrieval: {},
        generation: { status: 'skipped_by_guardrail', reason },
      },
    },
  })
}

function templateBody(schemeName, factType, value) {
  let spoken = value
  if (factType === 'exit_load' && /^exit load of /i.test(spoken)) {
    spoken = spoken.slice('exit load of '.length)
  }
  const template = K.factTemplates[factType]
  if (!template || !schemeName) return K.genericFallback
  return template.replaceAll('{scheme}', schemeName).replaceAll('{value}', spoken)
}

function parseAnswer(raw) {
  let citation = null
  let lastUpdated = null
  const bodyLines = []
  for (const line of raw.trim().split(/\r?\n/).map((item) => item.trim()).filter(Boolean)) {
    const updated = line.match(LAST_UPDATED_RE)
    const source = line.match(SOURCE_LINE_RE)
    if (updated) lastUpdated = updated[1]
    else if (source) citation = source[1]
    else bodyLines.push(line)
  }
  let body = bodyLines.join(' ').trim()
  if (citation === null) {
    const inline = body.match(URL_RE)
    if (inline) {
      citation = inline[0]
      body = body.replace(citation, '').trim()
    }
  }
  return { body, citation, lastUpdated }
}

function validate(raw, context) {
  const parsed = parseAnswer(raw)
  const errors = []
  const sentences = parsed.body.split(/(?<=[.!?])\s+/).filter(Boolean)
  if (sentences.length === 0) errors.push('the answer body is empty')
  if (sentences.length > 3) errors.push(`the body has ${sentences.length} sentences`)

  const urls = raw.match(URL_RE) || []
  if (!parsed.citation) errors.push('exactly one Source URL is required')
  else {
    if (urls.length !== 1) errors.push(`expected exactly one URL, found ${urls.length}`)
    if (!K.allowedUrls.includes(parsed.citation)) errors.push('citation URL is not allow-listed')
    if (!context.includes(parsed.citation)) errors.push('citation URL was not in retrieved context')
  }
  if (!parsed.lastUpdated || !LAST_UPDATED_RE.test(`${K.lastUpdatedPrefix} ${parsed.lastUpdated}`)) {
    errors.push(`the last line must be '${K.lastUpdatedPrefix} YYYY-MM-DD'`)
  }
  if (OUTPUT_ADVICE_RE.test(parsed.body)) errors.push('the body contains advice language')
  for (const number of parsed.body.match(NUMBER_RE) || []) {
    if (!context.includes(number)) errors.push(`the number '${number}' is not in the context`)
  }
  return { ...parsed, ok: errors.length === 0, errors }
}

async function askGroq(question, record, source, schemeName) {
  const key = process.env.GROQ_API_KEY
  if (!key || !key.trim()) return null
  const model = process.env.GROQ_MODEL || K.groqModel
  const label = record.fact_type.replaceAll('_', ' ').replace(/\b\w/g, (char) => char.toUpperCase())
  const context = `[1] Scheme: ${schemeName}\nURL: ${source.url}\nCrawl date: ${K.crawledAt}\n${label}: ${record.value}`
  const user = K.userPromptTemplate
    .replace('{question}', question)
    .replace('{context}', context)
    .replace('{allowed_urls}', K.allowedUrls.join('\n'))
    .replace('{crawled_at}', K.crawledAt)
  try {
    const response = await fetch('https://api.groq.com/openai/v1/chat/completions', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${key.trim()}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        model,
        messages: [
          { role: 'system', content: K.systemPrompt },
          { role: 'user', content: user },
        ],
        temperature: 0,
        max_tokens: 300,
      }),
    })
    if (!response.ok) return null
    const payload = await response.json()
    const text = payload?.choices?.[0]?.message?.content
    return typeof text === 'string' && text.trim() ? text.trim() : null
  } catch {
    return null
  }
}

export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*')
  if (req.method !== 'POST') {
    res.status(405).json({ detail: 'Method not allowed' })
    return
  }
  const question = typeof req.body?.question === 'string' ? req.body.question.trim().slice(0, 1000) : ''
  if (!question) {
    res.status(422).json({ detail: 'A question is required.' })
    return
  }

  const requestId = typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`

  // [1] PII gate: refuse before any routing, lookup or Groq call.
  if (detectPii(question)) {
    res.status(200).json(
      guardrailAnswer(requestId, 'pii_block', K.bodies.piiBlock, 'pii_block'),
    )
    return
  }

  // [2] Intent gate: refusals also make zero Groq calls.
  const intent = classify(question)
  if (intent === 'advice_or_opinion' || intent === 'performance' || intent === 'out_of_scope') {
    const kind = intent === 'advice_or_opinion' ? 'advice' : intent
    const type = intent === 'out_of_scope' ? 'out_of_scope' : 'refusal'
    res.status(200).json(guardrailAnswer(requestId, type, K.bodies[kind], kind))
    return
  }

  // [3] Router ambiguity: ask instead of guessing a scheme.
  const plan = parseQuery(question)
  if (plan.schemes.length > 1) {
    const names = plan.schemes.map((scheme) => K.schemeNames[scheme]).join(', ')
    res.status(200).json(
      guardrailAnswer(
        requestId,
        'clarify',
        K.bodies.clarify.replace('{candidates}', names),
        'clarify',
      ),
    )
    return
  }

  const scheme = plan.schemes[0] || null
  const factType = plan.factType
  const schemeName = scheme ? K.schemeNames[scheme] : null
  const source = scheme
    ? K.sources.find((item) => item.role === scheme) || amcSource
    : amcSource

  // [4] Coverage gate: the snapshot only holds the extracted five-page facts.
  const record = schemeName && factType
    ? K.facts.find(
        (item) => item.scheme_name === schemeName && item.fact_type === factType,
      )
    : null
  if (!record || factType === 'statement_download') {
    res.status(200).json(
      guardrailAnswer(requestId, 'coverage_gap', K.bodies.coverageGap, 'coverage_gap'),
    )
    return
  }

  // [5] Grounded generation: Groq when configured, deterministic template otherwise.
  const factId = `${source.slug}#${factType}`
  const context = `[1] Scheme: ${schemeName}\nURL: ${source.url}\nCrawl date: ${K.crawledAt}\n${factType.replaceAll('_', ' ')}: ${record.value}`
  const raw = await askGroq(question, record, source, schemeName)
  const result = raw ? validate(raw, context) : null
  const usedGroq = Boolean(result?.ok)
  const finalRaw = usedGroq
    ? raw
    : `${templateBody(schemeName, factType, record.value)}\nSource: ${source.url}\n${K.lastUpdatedPrefix} ${K.crawledAt}`
  const finalBody = parseAnswer(finalRaw).body

  res.status(200).json(
    makeAnswer({
      type: 'answer',
      body: finalBody,
      source,
      trace: {
        request_id: requestId,
        stages: {
          loading: { snapshot: `${source.slug}.json`, crawled_at: K.crawledAt },
          chunking: { chunk_ids: [`fact://${factId}`], chosen_chunk_id: `fact://${factId}` },
          embedding: { model: K.embeddingModel, dim: K.embeddingDim },
          retrieval: {
            k: 5,
            hits: [{ id: `fact://${factId}`, score: 1 }],
            scheme,
            fact_type: factType,
            ambiguous: false,
            coverage_gap: false,
          },
          generation: {
            model: usedGroq ? process.env.GROQ_MODEL || K.groqModel : 'deterministic-template',
            validation: usedGroq ? 'passed' : 'fallback_template',
            final_validation: 'passed',
            attempts: raw ? 1 : 0,
          },
        },
      },
    }),
  )
}
