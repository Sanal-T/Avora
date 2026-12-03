import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Search, RefreshCw } from 'lucide-react'
import { PageContainer, PageHeader } from '../../../components/shared/PageHeader'
import { Card } from '../../../components/ui/Card'
import { Button } from '../../../components/ui/Button'
import { StatusBadge } from '../../../components/shared/StatusBadge'
import { accountsApi, type AccountsRecord, type SchedulerLedger, type SchedulerLedgerEntry } from '../../../lib/api'
import { getCachedData, invalidateCache, setCachedData } from '../../../lib/cache'
import { SchedulerLedgerTable } from './SchedulerLedgerTable'

function outstanding(rows: SchedulerLedgerEntry[]) {
  const amount = rows.reduce((total, row) => total + (Number(row.amount) || 0), 0)
  const paid = rows.reduce((total, row) => total + (Number(row.paid) || 0), 0)
  return Math.max(0, amount - paid)
}

const financeAmount = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 0 })

export function AccountsListPage() {
  const [view, setView] = useState<'invoices' | SchedulerLedger>('invoices')
  const [schedulerRefresh, setSchedulerRefresh] = useState(0)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const cacheKey = `list:accounts:${statusFilter}`
  const [items, setItems] = useState<AccountsRecord[]>(() => getCachedData<AccountsRecord[]>(cacheKey) || [])
  const [summary, setSummary] = useState<{ payables: number; receivables: number; purchases: number; confirmed: number } | null>(null)
  const [summaryError, setSummaryError] = useState(false)
  const [loading, setLoading] = useState(() => !getCachedData(cacheKey))

  const load = async (force = false) => {
    if (force) {
      invalidateCache('list:accounts:')
    }
    const cached = !force && !search ? getCachedData<AccountsRecord[]>(cacheKey) : null
    if (cached) {
      setItems(cached)
      setLoading(false)
    } else {
      setLoading(true)
    }
    try {
      const res = await accountsApi.list({ page_size: 2000, status: statusFilter, search: search || undefined, compact: true })
      setItems(res.items)
      if (!search) setCachedData(cacheKey, res.items)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (view === 'invoices') load(false)
  }, [statusFilter, view])

  useEffect(() => {
    const request = new AbortController()
    setSummaryError(false)
    Promise.all([
      accountsApi.listSchedulerLedger('purchases', request.signal),
      accountsApi.listSchedulerLedger('work-confirmed', request.signal),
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
  }, [schedulerRefresh])

  const financeCards = [
    { label: 'Purchases', count: summary?.purchases, amountLabel: 'Pending payables', amount: summary?.payables, view: 'purchases' },
    { label: 'Work Confirmed', count: summary?.confirmed, amountLabel: 'Balance receivables', amount: summary?.receivables, view: 'work-confirmed' },
  ] as const

  return (
    <PageContainer>
      <PageHeader
        title="Accounts & Financial Tracking"
        description="Track AVORA invoices and view customer balances and vendor payments from Designer Scheduler."
        actions={
          <Button variant="outline" size="sm" onClick={() => {
            if (view === 'invoices') load(true)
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

      {view !== 'invoices' ? (
        <>
          <Button className="mb-4" size="sm" variant="outline" onClick={() => setView('invoices')}>
            Back to AVORA Invoices
          </Button>
          <SchedulerLedgerTable key={view} ledger={view} refresh={schedulerRefresh} />
        </>
      ) : (
      <>
      <Card className="p-4 mb-6">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search by accounts # or project..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && load()}
              className="w-full pl-9 pr-3 py-2 text-sm border rounded-md bg-background"
            />
          </div>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-2 text-sm border rounded-md bg-background"
          >
            <option value="all">All Statuses</option>
            <option value="Sent to Accounts">Sent to Accounts</option>
            <option value="Invoice Generated">Invoice Generated</option>
            <option value="Payment Pending">Payment Pending</option>
            <option value="Partially Paid">Partially Paid</option>
            <option value="Fully Paid">Fully Paid</option>
            <option value="Closed">Closed</option>
          </select>
        </div>
      </Card>

      <Card className="overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-sm text-muted-foreground">Loading accounts records...</div>
        ) : items.length === 0 ? (
          <div className="p-8 text-center text-sm text-muted-foreground">
            No accounts records found. Records appear here once completed production work orders are transferred to Accounts.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-muted/40 border-b text-xs uppercase text-muted-foreground">
                <tr>
                  <th className="px-4 py-3">Accounts #</th>
                  <th className="px-4 py-3">Project</th>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">Invoiced</th>
                  <th className="px-4 py-3">Received</th>
                  <th className="px-4 py-3">Outstanding</th>
                  <th className="px-4 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {items.map((a) => (
                  <tr key={a.id} className="hover:bg-muted/20">
                    <td className="px-4 py-3 font-medium">
                      <Link to={`/accounts/${a.id}`} className="text-primary hover:underline">
                        {a.accounts_number}
                      </Link>
                    </td>
                    <td className="px-4 py-3">{a.project_number} — {a.project_name}</td>
                    <td className="px-4 py-3">{a.customer_name || '-'}</td>
                    <td className="px-4 py-3">₹{Number(a.total_invoiced || 0).toLocaleString()}</td>
                    <td className="px-4 py-3">₹{Number(a.total_received || 0).toLocaleString()}</td>
                    <td className="px-4 py-3 font-medium">₹{Number(a.outstanding_amount || 0).toLocaleString()}</td>
                    <td className="px-4 py-3"><StatusBadge status={a.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      </>
      )}
    </PageContainer>
  )
}
