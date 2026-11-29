import { useCallback, useState } from 'react'
import ChatShell from './components/ChatShell.jsx'
import { askQuestion } from './api.js'

const newId = () =>
  typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : String(Date.now() + Math.random())

export default function App() {
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const send = useCallback(
    async (question) => {
      if (loading || !question?.trim()) return
      setError('')
      setMessages((previous) => [
        ...previous,
        { id: newId(), role: 'user', question: question.trim() },
      ])
      setLoading(true)
      try {
        const payload = await askQuestion(question.trim())
        setMessages((previous) => [
          ...previous,
          { id: newId(), role: 'assistant', ...payload },
        ])
      } catch (caught) {
        setError(
          caught?.message || 'The fact service is unavailable. Please try again.',
        )
      } finally {
        setLoading(false)
      }
    },
    [loading],
  )

  return (
    <ChatShell
      messages={messages}
      loading={loading}
      error={error}
      onSend={send}
    />
  )
}
