import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { PageContainer, PageHeader } from '../../../components/shared/PageHeader'
import { Card } from '../../../components/ui/Card'
import { Button } from '../../../components/ui/Button'
import { accountsApi, type SchedulerLedger, type SchedulerLedgerEntry } from '../../../lib/api'
import type { RangeKey } from '../../../data/dashboard'
import { rangeDates } from '../../../lib/dates'
import { SchedulerLedgerTable } from './SchedulerLedgerTable'

function outstanding(rows: SchedulerLedgerEntry[]) {
  const amount = rows.reduce((total, row) => total + (Number(row.amount) || 0), 0)
  const paid = rows.reduce((total, row) => total + (Number(row.paid) || 0), 0)
  return Math.max(0, amount - paid)
}

const financeAmount = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 0 })

export function AccountsListPage({ rangeId }: { rangeId: RangeKey }) {
  const { dateFrom, dateTo } = rangeDates(rangeId)
  const [searchParams] = useSearchParams()
  const paramLedger = searchParams.get('ledger')
  const initialLedger: SchedulerLedger =
    paramLedger === 'purchases' || paramLedger === 'work-confirmed' || paramLedger === 'billing'
      ? paramLedger
      : 'billing'
  const [view, setView] = useState<SchedulerLedger>(initialLedger)
  const initialSearch = searchParams.get('search') || ''
  const [schedulerRefresh, setSchedulerRefresh] = useState(0)
  const [summary, setSummary] = useState<{ payables: number; receivables: number; purchases: number; confirmed: number } | null>(null)
  const [summaryError, setSummaryError] = useState(false)

  useEffect(() => {
    const request = new AbortController()
    setSummary(null)
    setSummaryError(false)
    const options = { dateFrom, dateTo, signal: request.signal }
    Promise.all([
      accountsApi.listSchedulerLedger('purchases', options),
      accountsApi.listSchedulerLedger('work-confirmed', options),
    ]).then(([purchases, confirmed]) => {
      if (!request.signal.aborted) {
        setSummary({
          payables: outstanding(purchases),
          receivables: outstanding(confirmed),
          purchases: purchases.length,
          confirmed: confirmed.length,
        })
      }
    }).catch(() => {
      if (!request.signal.aborted) {
        setSummary(null)
        setSummaryError(true)
      }
    })
    return () => request.abort()
  }, [schedulerRefresh, dateFrom, dateTo])

  const financeCards = [
    { label: 'Purchases', count: summary?.purchases, amountLabel: 'Pending payables', amount: summary?.payables, view: 'purchases' },
    { label: 'Work Confirmed', count: summary?.confirmed, amountLabel: 'Balance receivables', amount: summary?.receivables, view: 'work-confirmed' },
  ] as const

  return (
    <PageContainer>
      <PageHeader
        title="Accounts & Financial Tracking"
        description="View billing documents, customer balances, and vendor payments from Designer Scheduler."
        actions={
          <Button variant="outline" size="sm" onClick={() => {
            setSchedulerRefresh((value) => value + 1)
          }}>
            <RefreshCw className="h-4 w-4 mr-1.5" />
            Refresh
          </Button>
        }
      />

      <section aria-label="Designer Scheduler finance summary" className="mb-6">
        <h2 className="mb-2 text-xs font-medium text-muted-foreground">Designer Scheduler finance</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {financeCards.map((card) => (
            <Card key={card.view} className={view === card.view ? 'ring-1 ring-primary' : undefined}>
              <button
                type="button"
                aria-pressed={view === card.view}
                className="flex w-full flex-wrap items-start justify-between gap-4 rounded-[inherit] p-4 text-left hover:bg-muted/30"
                onClick={() => setView(card.view)}
              >
                <span>
                  <span className="block text-xs font-medium text-muted-foreground">{card.label}</span>
                  <span className="mt-1.5 block font-display text-2xl font-extrabold tabular-nums">{card.count ?? '—'}</span>
                </span>
                <span className="text-right">
                  <span className="block text-xs font-medium text-muted-foreground">{card.amountLabel}</span>
                  <span className="mt-1.5 block font-display text-2xl font-extrabold tabular-nums">
                    {card.amount === undefined ? '—' : financeAmount.format(card.amount)}
                  </span>
                </span>
              </button>
            </Card>
          ))}
        </div>
        {summaryError && <p role="alert" className="mt-2 text-sm text-rose-500">Could not load Scheduler finance totals. Use Refresh to try again.</p>}
      </section>

      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 className="font-semibold">{view === 'billing' ? 'Scheduler Billing Documents' : view === 'purchases' ? 'Purchases' : 'Work Confirmed'}</h2>
        {view !== 'billing' && (
          <Button size="sm" variant="outline" onClick={() => setView('billing')}>
            Back to Billing Documents
          </Button>
        )}
      </div>
      <SchedulerLedgerTable key={view} ledger={view} refresh={schedulerRefresh} dateFrom={dateFrom} dateTo={dateTo} initialSearch={initialSearch} />
    </PageContainer>
  )
}
