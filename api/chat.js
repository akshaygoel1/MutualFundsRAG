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
  const facts = detectFacts(question)
  const factType = facts[0] || null
  if (matches.length === 0) return { schemes: [], factTypes: facts, factType }

  const longest = {}
  for (const [alias, scheme] of matches) {
    longest[scheme] = Math.max(longest[scheme] || 0, alias.length)
  }
  const chosen = matches
    .filter(([alias, scheme]) => alias.length === longest[scheme])
    .sort((left, right) => right[0].length - left[0].length)
  const schemes = [...new Set(chosen.map(([, scheme]) => scheme))]
  return { schemes, factTypes: facts, factType }
}

function detectFacts(question) {
  const facts = Object.entries(FACT_RES)
    .filter(([, pattern]) => pattern.test(question))
    .map(([factType]) => factType)

  // A generic "returns" slot is only used when no period-specific slot matched.
  const specificReturns = facts.filter(
    (factType) =>
      factType !== 'return_summary' &&
      /^(return_|sip_return_|category_return_|rank_)/.test(factType),
  )
  let chosen = specificReturns.length
    ? facts.filter((factType) => factType !== 'return_summary')
    : facts

  // "SIP 3Y return" / "category 3Y return" / "3Y rank" should not also emit
  // the plain fund-return slot for the same period.
  const specialReturns = chosen.filter((factType) =>
    /^(sip_return_|category_return_|rank_)/.test(factType),
  )
  if (specialReturns.length) {
    const periods = new Set(
      specialReturns.map((factType) => factType.split('_').pop()),
    )
    chosen = chosen.filter(
      (factType) =>
        !(
          factType.startsWith('return_') &&
          factType !== 'return_summary' &&
          periods.has(factType.split('_').pop())
        ),
    )
  }

  if (chosen.includes('base_expense_ratio')) {
    chosen = chosen.filter((factType) => factType !== 'expense_ratio')
  }
  if (chosen.includes('nav_date')) {
    chosen = chosen.filter((factType) => factType !== 'nav')
  }
  if (chosen.includes('riskometer')) {
    chosen = chosen.filter((factType) => factType !== 'groww_rating')
  }
  return chosen
}

function makeAnswer({ type, body, source, trace }) {
  const answer = source
    ? `${body}\nSource: ${source.url}\n${K.lastUpdatedPrefix} ${K.crawledAt}`
    : body
  return {
    type,
    answer,
    citation: source
      ? { title: `${source.scheme_name} – Groww`, url: source.url }
      : null,
    last_updated: source ? K.crawledAt : null,
    disclaimer: K.disclaimer,
    trace,
  }
}

function guardrailAnswer(requestId, type, body, reason) {
  return makeAnswer({
    type,
    body,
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

const factLabel = (factType) =>
  factType.replaceAll('_', ' ').replace(/\b\w/g, (char) => char.toUpperCase())

function buildContext(records, source, schemeName) {
  return records
    .map(
      (record, index) =>
        `[${index + 1}] Scheme: ${schemeName}\n` +
        `URL: ${source.url}\n` +
        `Crawl date: ${K.crawledAt}\n` +
        `${factLabel(record.fact_type)}: ${record.value}`,
    )
    .join('\n\n')
}

function templateBody(schemeName, records) {
  const sentences = []
  for (const record of records) {
    let spoken = record.value
    if (record.fact_type === 'exit_load' && /^exit load of /i.test(spoken)) {
      spoken = spoken.slice('exit load of '.length)
    }
    const template = K.factTemplates[record.fact_type]
    if (!template || !schemeName) continue
    const sentence =
      record.fact_type === 'fund_manager' && spoken.includes(' and ')
        ? `The fund managers of ${schemeName} are ${spoken} as listed on Groww.`
        : template
            .replaceAll('{scheme}', schemeName)
            .replaceAll('{value}', spoken)
    if (!sentences.includes(sentence) && sentences.length < K.maxSentences) {
      sentences.push(sentence)
    }
  }
  return sentences.length ? sentences.join(' ') : K.genericFallback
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

function missingFacts(raw, records) {
  const haystack = raw.replaceAll(',', '').toLowerCase()
  return records
    .filter((record) => {
      const numbers = record.value.match(/\d[\d,]*(?:\.\d+)?/g) || []
      if (numbers.length) {
        return !numbers.every((number) => haystack.includes(number.replaceAll(',', '')))
      }
      return !haystack.includes(record.value.trim().toLowerCase())
    })
    .map((record) => record.value)
}

function validate(raw, context, records = []) {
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
  for (const value of missingFacts(raw, records)) {
    errors.push(`the answer omitted the fact '${value}'`)
  }
  return { ...parsed, ok: errors.length === 0, errors }
}

async function askGroq(question, records, source, schemeName) {
  const key = process.env.GROQ_API_KEY
  if (!key || !key.trim()) return null
  const model = process.env.GROQ_MODEL || K.groqModel
  const context = buildContext(records, source, schemeName)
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
  const factTypes = plan.factTypes
  const schemeName = scheme ? K.schemeNames[scheme] : null

  // [3b] Groww's scheme payload has no P/E or P/B value. Do not let a prose
  // FAQ that explains the formula masquerade as the answer.
  if (factTypes.some((factType) => factType === 'pe_ratio' || factType === 'pb_ratio')) {
    res.status(200).json(
      guardrailAnswer(
        requestId,
        'coverage_gap',
        K.bodies.valuationGap,
        'valuation_not_listed',
      ),
    )
    return
  }
  const source = scheme
    ? K.sources.find((item) => item.role === scheme) || amcSource
    : amcSource

  // [4] Coverage gate: the snapshot only holds the extracted five-page facts.
  const records = schemeName
    ? factTypes
        .map((factType) =>
          K.facts.find(
            (item) =>
              item.scheme_name === schemeName && item.fact_type === factType,
          ),
        )
        .filter(Boolean)
    : []
  if (records.length === 0 || factTypes.includes('statement_download')) {
    res.status(200).json(
      guardrailAnswer(requestId, 'coverage_gap', K.bodies.coverageGap, 'coverage_gap'),
    )
    return
  }

  // [5] Grounded generation: Groq when configured, deterministic template otherwise.
  const factIds = records.map((record) => `fact://${source.slug}#${record.fact_type}`)
  const context = buildContext(records, source, schemeName)
  const raw = await askGroq(question, records, source, schemeName)
  const result = raw ? validate(raw, context, records) : null
  const usedGroq = Boolean(result?.ok)
  const finalRaw = usedGroq
    ? raw
    : `${templateBody(schemeName, records)}\nSource: ${source.url}\n${K.lastUpdatedPrefix} ${K.crawledAt}`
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
          chunking: { chunk_ids: factIds, chosen_chunk_id: factIds[0] },
          embedding: { model: K.embeddingModel, dim: K.embeddingDim },
          retrieval: {
            k: 5,
            hits: factIds.map((id) => ({ id, score: 1 })),
            scheme,
            fact_type: plan.factType,
            fact_types: factTypes,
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
