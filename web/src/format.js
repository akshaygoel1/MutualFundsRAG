export function formatDate(value) {
  if (!value) return ''
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return value
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(date)
}

/** Client-side mirror of the server PII gate, so user bubbles never echo identifiers. */
export function redactForDisplay(text) {
  return (text || '')
    .replace(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi, '[REDACTED]')
    .replace(/\b[A-Z]{5}\d{4}[A-Z]\b/g, '[REDACTED]')
    .replace(/\b\d{4}(?:[\s-]?\d{4}){2}\b/g, '[REDACTED]')
    .replace(/\b\d{10,18}\b/g, '[REDACTED]')
}

/** Remove the backend's Source / Last updated lines before rendering the body. */
export function splitAnswer(raw) {
  return (raw || '')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(
      (line) =>
        line &&
        !/^source:/i.test(line) &&
        !line.startsWith('Last updated from sources:'),
    )
    .join(' ')
}
