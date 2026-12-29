import { useLiveRefresh } from '../../../lib/hooks'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { RefreshCw } from 'lucide-react'
import { PageContainer, PageHeader } from '../../../components/shared/PageHeader'
import { Button } from '../../../components/ui/Button'
import type { RangeKey } from '../../../data/dashboard'
import { rangeDates } from '../../../lib/dates'
import { initialFilter, purchaseDates, PurchaseControls, selectPurchases } from './PurchaseControls'
import { SchedulerLedgerTable } from './SchedulerLedgerTable'
import { WorkflowStageRegister } from '../WorkflowStageRegister'
import { accountsApi, type SchedulerLedgerEntry } from '../../../lib/api'

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 0 })

function useLedger(ledger: 'purchases' | 'work-confirmed' | 'billing', refresh: number, dateFrom?: string, dateTo?: string) {
  const [items, setItems] = useState<SchedulerLedgerEntry[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const request = new AbortController()
    setError('')
    accountsApi.listSchedulerLedger(ledger, { dateFrom, dateTo, signal: request.signal })
      .then((rows) => {
        if (!request.signal.aborted) setItems(rows)
      })
      .catch((err: unknown) => {
        if (!request.signal.aborted) setError(err instanceof Error ? err.message : 'Could not load Scheduler accounts.')
      })
    return () => request.abort()
  }, [ledger, refresh, dateFrom, dateTo])
  return { items, error }
}

export function AccountsListPage({ rangeId }: { rangeId: RangeKey }) {
  const [params] = useSearchParams()
  return <AccountsLedger key={rangeId + params.toString()} rangeId={rangeId} />
}

function AccountsLedger({ rangeId }: { rangeId: RangeKey }) {
  const { dateFrom, dateTo } = rangeDates(rangeId)
  const [searchParams] = useSearchParams()
  const requestedLedger = searchParams.get('ledger')
  const view = requestedLedger === 'billing' || requestedLedger === 'payment' || requestedLedger === 'work-confirmed' ? requestedLedger : 'purchases'
  const initialSearch = searchParams.get('search') || ''
  const [schedulerRefresh, setSchedulerRefresh] = useState(0)

  const [filter, setFilter] = useState(initialFilter)
  const [search, setSearch] = useState(initialSearch)
  const dates = purchaseDates(filter, { dateFrom, dateTo })
  const purchases = useLedger('purchases', schedulerRefresh, dates.dateFrom, dates.dateTo)
  const selection = selectPurchases(purchases.items ?? [], filter, view === 'purchases' ? search : '')
  const confirmed = useLedger('work-confirmed', schedulerRefresh, dateFrom, dateTo)
  const billing = useLedger('billing', schedulerRefresh, dateFrom, dateTo)
  useLiveRefresh(() => setSchedulerRefresh(value => value + 1))
  const cards = [
    { ledger: 'purchases', title: 'Purchases', label: 'Pending payables', ...purchases, items: purchases.items ? selection.rows : null },
    { ledger: 'work-confirmed', title: 'Work Confirmed', label: 'Pending receivables', ...confirmed },
  ] as const
  const active = view === 'purchases' ? cards[0] : cards[1]

  return (
    <PageContainer>
      <PageHeader
        title="Accounts & Financial Tracking"
        description={view === 'purchases'
          ? 'View purchases and pending vendor payments from Designer Scheduler.'
          : 'View confirmed work and customer balances from Designer Scheduler.'}
        actions={
          <Button variant="outline" size="sm" onClick={() => {
            setSchedulerRefresh((value) => value + 1)
          }}>
            <RefreshCw className="h-4 w-4 mr-1.5" />
            Refresh
          </Button>
        }
      />

      <nav aria-label="Accounts ledgers" className="mb-6 grid gap-4 sm:grid-cols-2">
        {cards.map(({ ledger, title, label, items, error }) => (
          <Link
            key={ledger}
            to={ledger === 'purchases' ? '/accounts' : '/accounts?ledger=work-confirmed'}
            aria-current={view === ledger ? 'page' : undefined}
            className="flex flex-wrap justify-between gap-4 rounded-xl border border-border bg-card p-4 shadow-card hover:bg-muted/30 aria-[current=page]:ring-1 aria-[current=page]:ring-primary"
          >
            <span>
              <span className="block text-xs font-medium text-muted-foreground">{title}</span>
              <span className="mt-1.5 block font-display text-2xl font-extrabold tabular-nums">{items?.length ?? '—'}</span>
            </span>
            <span className="text-right">
              <span className="block text-xs font-medium text-muted-foreground">{label}</span>
              <span className="mt-1.5 block font-display text-2xl font-extrabold tabular-nums">
                {error ? 'Unavailable' : items ? money.format(items.reduce((sum, row) => sum + Number(row.balance ?? 0), 0)) : '—'}
              </span>
            </span>
          </Link>
        ))}
      </nav>
      <nav className="flex gap-3 mb-5" aria-label="Accounts workflow">
        {(['billing', 'payment'] as const).map(ledger => (
          <Link key={ledger} to={'/accounts?ledger=' + ledger} aria-current={view === ledger ? 'page' : undefined}
            className="rounded-lg border border-border bg-card px-4 py-2 text-sm font-medium aria-[current=page]:border-primary aria-[current=page]:text-primary">
            {ledger === 'billing' ? 'Billing' : 'Payment'}
          </Link>
        ))}
      </nav>
      {view === 'billing' && <>
        <h2 className="mb-4 font-semibold">Billing documents</h2>
        <SchedulerLedgerTable ledger="billing" {...billing} refresh={schedulerRefresh} search={search} setSearch={setSearch} />
      </>}
      {view === 'payment' && <>
        <h2 className="mb-4 font-semibold">Customer payments and balances</h2>
        <SchedulerLedgerTable ledger="work-confirmed" {...confirmed} refresh={schedulerRefresh} search={search} setSearch={setSearch} />
      </>}
      {view === 'billing' || view === 'payment' ? <WorkflowStageRegister key={view} title={view === 'billing' ? 'Billing workflow' : 'Payment workflow'}
        stages={view} dateFrom={dateFrom} dateTo={dateTo} refresh={schedulerRefresh} financialRows={confirmed.items} /> : <>
      <h2 className="mb-4 font-semibold">{active.title}</h2>
      {view === 'purchases' && <PurchaseControls filter={filter} change={setFilter} dates={dates}
        selection={selection} search={search} ready={!!purchases.items} />}
      <SchedulerLedgerTable
        key={view + ':' + initialSearch}
        ledger={active.ledger}
        items={active.items}
        error={active.error}
        refresh={schedulerRefresh}
        search={search} setSearch={setSearch}
      />
      </>}
    </PageContainer>
  )
}
