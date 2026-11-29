const configuredBase = import.meta.env.VITE_API_BASE
// Local dev talks to FastAPI on :8000; production builds (including Vercel)
// use the same-origin /api/v1/chat rewrite so no public backend URL is needed.
const API_BASE =
  configuredBase === undefined || configuredBase === null
    ? import.meta.env.PROD
      ? ''
      : 'http://127.0.0.1:8000'
    : configuredBase

const SAFE_ERROR = 'The fact service is unavailable. Please try again.'

/**
 * Ask the backend one question. Errors never include the caller's question,
 * so a failed request cannot echo personal or account details back to the UI.
 */
export async function askQuestion(question, signal) {
  let response
  try {
    response = await fetch(`${API_BASE}/api/v1/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
      signal,
    })
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new Error(SAFE_ERROR)
  }

  if (!response.ok) {
    let detail = SAFE_ERROR
    try {
      const payload = await response.json()
      if (typeof payload?.detail === 'string' && payload.detail.length < 200) {
        detail = payload.detail
      }
    } catch {
      // Keep the safe generic message when the body is not JSON.
    }
    const error = new Error(detail)
    error.status = response.status
    throw error
  }

  return response.json()
}
