import { useLiveRefresh } from '../../../lib/hooks'
import { useState, useEffect } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import {
  ArrowLeft,
  FileEdit,
  CheckCircle2,
  Factory,
  Loader2,
  Download,
} from 'lucide-react'
import { PageContainer } from '../../../components/shared/PageHeader'
import { Button } from '../../../components/ui/Button'
import { QuotationReport } from './QuotationReport'
import { QuotationReviewPanel } from './QuotationReviewPanel'
import { apiFetch, quotationApi, type Quotation } from '../../../lib/api'
import { toast } from '../../../lib/toast'

export function QuotationDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const [downloading, setDownloading] = useState(false)
  const [switching, setSwitching] = useState(false)
  const [quotation, setQuotation] = useState<Quotation | null>(null)
  const [loading, setLoading] = useState(true)
  const [approving, setApproving] = useState(false)
  const [converting, setConverting] = useState(false)

  useEffect(() => {
    let current = true
    async function load() {
      if (!id) return
      setLoading(true)
      try {
        let key = id
        if (!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) {
          const list = await quotationApi.listQuotations({ search: id, page_size: 100 })
          const match = list.items.find(item => item.quotation_number === id)
          if (!match) throw new Error('Quotation not found')
          key = match.id
        }
        const result = await quotationApi.getQuotation(key)
        if (current) setQuotation(result)
      } catch {
        if (current) setQuotation(null)
      } finally {
        if (current) setLoading(false)
      }
    }
    void load()
    return () => { current = false }
  }, [id])

  useLiveRefresh(() => {
    if (!quotation) return
    const selected = quotation.option_index
    const custom = selected !== quotation.saved_option_index
    const suffix = custom ? '?option_index=' + selected : ''
    apiFetch<Quotation>('/api/quotations/' + quotation.id + suffix)
      .then(next => setQuotation(current =>
        current?.id === next.id && current.option_index === selected ? next : current))
      .catch(() => {})
  }, Boolean(quotation?.is_read_only && !switching && !approving && !converting))

  async function selectOption(index: number) {
    if (!quotation || switching || index === quotation.option_index) return
    setSwitching(true)
    try {
      const next = await apiFetch<Quotation>(`/api/quotations/${quotation.id}?option_index=${index}`)
      setQuotation(current => current?.id === next.id ? next : current)
    } catch {
      toast.error('Could not load option', 'The previous selection is still displayed.')
    } finally {
      setSwitching(false)
    }
  }

  async function downloadReport() {
    if (!quotation) return
    setDownloading(true)
    try {
      const index = (quotation.options?.length ?? 0) > 1 ? quotation.option_index : null
      const query = index == null ? '' : `?option_index=${index}`
      const pdf = await apiFetch<Blob>(`/api/quotations/${quotation.id}/report.pdf${query}`)
      const link = document.createElement('a')
      link.href = URL.createObjectURL(pdf)
      const suffix = index == null ? '' : `-option-${index + 1}`
      link.download = 'Avora-quotation-' + quotation.quotation_number.replace(/[^a-zA-Z0-9_.-]/g, '_') + suffix + '.pdf'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 60000)
    } catch (error) {
      toast.error('PDF download failed', error instanceof Error ? error.message : 'Please retry.')
    } finally {
      setDownloading(false)
    }
  }

  const handleApproveQuotation = async () => {
    if (!quotation) return
    setApproving(true)
    try {
      const updated = await quotationApi.updateQuotationStatus(quotation.id, {
        status: 'Approved',
        notes: 'Approved via quotation detail screen',
      })
      setQuotation(updated)
      toast.success(
        'Quotation Approved',
        `${updated.quotation_number} status updated to Approved in PostgreSQL!`,
      )
    } catch (err: any) {
      toast.error('Approval Failed', err.message || 'Could not approve quotation')
    } finally {
      setApproving(false)
    }
  }

  const handleConvertToWorkOrder = async () => {
    if (!quotation) return
    setConverting(true)
    try {
      const res = await quotationApi.convertToWorkOrder(quotation.id)
      toast.success(
        'Production Work Order Initialized',
        `Work order ${res.work_order_number} created and dispatched to shop floor.`,
      )
      navigate(`/production/${res.work_order_id}`)
    } catch (err: any) {
      toast.error('Work Order Generation Failed', err.message || 'Could not convert quotation')
    } finally {
      setConverting(false)
    }
  }

  if (loading) {
    return (
      <PageContainer>
        <div className="py-20 flex flex-col items-center justify-center gap-3 text-muted-foreground text-sm">
          <Loader2 className="size-6 animate-spin text-primary" />
          <span>Loading quotation details from database…</span>
        </div>
      </PageContainer>
    )
  }

  if (!quotation) {
    return (
      <PageContainer>
        <div className="py-12 text-center">
          <p className="text-base font-semibold">Could not load this quotation. Check the source connection or reopen it from the registry.</p>
          <Button className="mt-4" onClick={() => navigate('/quotations/list')}>
            Back to Registry
          </Button>
        </div>
      </PageContainer>
    )
  }

  const status = quotation.status.toLowerCase()
  return (
    <PageContainer>
      <div className="flex flex-wrap gap-3 items-center justify-between">
        <Link
          to="/quotations/list"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="size-3.5" />
          <span>Back to Quotations Registry</span>
        </Link>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="primary" disabled={downloading || switching} onClick={downloadReport}>
            <Download className="mr-1 size-4" /> {downloading ? 'Preparing PDF...' : 'Download PDF'}
          </Button>
          {!quotation.is_read_only && <Button
            variant="outline"
            size="sm"
            onClick={() => navigate(`/quotations/builder?id=${quotation.id}`)}
          >
            <FileEdit className="size-3.5 mr-1" />
            Open in Builder
          </Button>}

          {!quotation.is_read_only && status !== 'approved' && status !== 'converted' && (
            <Button
              variant="outline"
              size="sm"
              onClick={handleApproveQuotation}
              disabled={approving}
              className="text-success border-success/30 hover:bg-success-soft"
            >
              {approving ? <Loader2 className="size-3.5 animate-spin mr-1" /> : <CheckCircle2 className="size-3.5 mr-1" />}
              <span>Approve Quotation</span>
            </Button>
          )}

          {!quotation.is_read_only && status === 'approved' && (
            <Button
              variant="primary"
              size="sm"
              onClick={handleConvertToWorkOrder}
              disabled={converting}
            >
              {converting ? <Loader2 className="size-3.5 animate-spin mr-1" /> : <Factory className="size-3.5 mr-1" />}
              <span>Generate Work Order</span>
            </Button>
          )}
        </div>
      </div>

      {quotation.options && quotation.options.length > 1 && (
        <section aria-label="Quotation options" className="space-y-2">
          <h2 className="text-sm font-semibold">Quotation options</h2>
          <div className="flex flex-wrap gap-3">
            {quotation.options.map((option, index) => (
              <button key={index} type="button" aria-pressed={index === quotation.option_index}
                disabled={switching || downloading} onClick={() => selectOption(index)}
                className="min-w-40 flex-1 rounded-xl border bg-card px-4 py-3 text-left hover:border-primary/60 aria-pressed:border-primary aria-pressed:bg-primary/10 disabled:opacity-70">
                <span className="flex items-center justify-between gap-2 text-sm font-semibold">
                  {option.label}
                  {index === quotation.option_index && <CheckCircle2 className="size-4 text-primary" />}
                </span>
                <span className="mt-1 block text-lg font-bold tabular-nums">
                  {option.total == null ? '—' : Number(option.total).toLocaleString('en-IN', { style: 'currency', currency: quotation.currency })}
                </span>
                {index === quotation.saved_option_index && <span className="text-xs text-muted-foreground">Saved option</span>}
              </button>
            ))}
          </div>
          <p role="status" className="text-xs text-muted-foreground">
            {switching ? 'Loading option…' : 'The details and PDF follow your selection. The saved quotation stays unchanged.'}
          </p>
        </section>
      )}
      {quotation.is_read_only && quotation.source_quote_id && <QuotationReviewPanel key={quotation.id} quotation={quotation}
        onRevision={() => { void apiFetch<Quotation>(`/api/quotations/${quotation.id}${quotation.option_index == null ? '' : `?option_index=${quotation.option_index}`}`).then(next => setQuotation(current => current?.id === next.id ? next : current)).catch(() => toast.error('Reload quotation', 'Revision was sent. Reload to see the updated status.')) }} />}
      <article className="space-y-5" aria-busy={switching}>
        <QuotationReport quote={quotation} />
      </article>
    </PageContainer>
  )
}
