import { useEffect, useRef, useState } from 'react'
import { MessageSquare } from 'lucide-react'
import { Button } from '../../../components/ui/Button'
import { quotationReviewApi, type Quotation, type QuotationReviewMessage } from '../../../lib/api'

function messageId() {
  const hex = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20)}`
}

export function QuotationReviewPanel({ quotation, onRevision }: { quotation: Quotation; onRevision: () => void }) {
  const [messages, setMessages] = useState<QuotationReviewMessage[]>([])
  const [body, setBody] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const pendingMessage = useRef<{ id: string; body: string; kind: string; scope: number | null } | null>(null)
  const quoteId = quotation.id

  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const result = await quotationReviewApi.list(quoteId)
        if (active) { setMessages(result); setError(''); setLoading(false) }
      } catch (err) {
        if (active) { setError(err instanceof Error ? err.message : 'Could not load reviews.'); setLoading(false) }
      }
    }
    void load()
    const interval = window.setInterval(load, 15000)
    return () => { active = false; window.clearInterval(interval) }
  }, [quoteId])

  const submit = async (kind: 'comment' | 'revision') => {
    const text = body.trim()
    if (!text || busy) return
    const scope = kind === 'revision' ? quotation.option_index ?? 0 : null
    const current = pendingMessage.current
    const id = current?.body === text && current.kind === kind && current.scope === scope ? current.id : messageId()
    pendingMessage.current = { id, body: text, kind, scope }
    setBusy(true)
    setError('')
    try {
      setMessages(await quotationReviewApi.post(quoteId, {
        message_id: id, kind, body: text, option_index: scope, row_revision: quotation.source_row_revision,
      }))
      pendingMessage.current = null
      setBody('')
      if (kind === 'revision') onRevision()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send review.')
    } finally { setBusy(false) }
  }

  const revisionPending = messages.some(message => message.state === 'required')
  return (
    <section id="quotation-review" className="rounded-xl border border-border bg-card p-4 space-y-3">
      <div className="flex items-center gap-2">
        <MessageSquare className="size-4 text-primary" />
        <h2 className="text-sm font-semibold">Internal quotation review</h2>
        {revisionPending && <span className="rounded bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900">Revision required</span>}
      </div>
      {loading ? <p className="text-xs text-muted-foreground">Loading discussion…</p> : messages.length === 0 ? <p className="text-xs text-muted-foreground">No comments yet.</p> : (
        <div className="max-h-80 overflow-y-auto divide-y divide-border">
          {messages.map(message => <div key={message.id} className="py-2 space-y-1">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <strong>{message.author_name}</strong>
              <span className="text-muted-foreground">{message.author_system === 'avora' ? 'AVORA' : 'Quotation System'} · {new Date(message.created_at).toLocaleString()}</span>
              {message.kind !== 'comment' && <span className="font-semibold text-primary">{message.kind === 'revision' ? `Revision ${message.state === 'required' ? 'required' : message.state === 'submitted' ? 'submitted' : 'approved'}` : 'Resubmitted'}</span>}
              {message.option_label && <span className="text-muted-foreground">{message.option_label}</span>}
            </div>
            <p className="whitespace-pre-wrap break-words text-sm">{message.body}</p>
          </div>)}
        </div>
      )}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
      <textarea aria-label="Review comment" value={body} onChange={event => setBody(event.target.value)} rows={3} maxLength={4000}
        placeholder="Write an internal comment or describe the corrections required…" disabled={busy}
        className="w-full rounded-lg border border-border bg-background p-3 text-sm" />
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={busy || !body.trim() || loading} onClick={() => void submit('comment')}>Add comment</Button>
        <Button size="sm" disabled={busy || !body.trim() || loading || revisionPending || !quotation.source_row_revision} onClick={() => void submit('revision')}>
          Request revision · {quotation.options?.[quotation.option_index ?? 0]?.label || 'Option 1'}
        </Button>
      </div>
    </section>
  )
}
