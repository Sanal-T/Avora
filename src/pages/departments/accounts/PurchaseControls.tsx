import { useState } from 'react'
import { Building2, FileSpreadsheet, FileText, Layers, Loader2, Store, CircleHelp } from 'lucide-react'
import { apiFetch, type SchedulerLedgerEntry as Row } from '../../../lib/api'
import { toISO } from '../../../lib/dates'
import { Button } from '../../../components/ui/Button'
import { Card } from '../../../components/ui/Card'

const destinations = { All: Layers, Site: Building2, Store, Unassigned: CircleHelp }
type Destination = keyof typeof destinations
type Period = 'Dashboard' | 'Daily' | 'Weekly' | 'Monthly'
const purchaseSortOptions = {
  'date-desc': 'Date · Newest first',
  'date-asc': 'Date · Oldest first',
  'site-asc': 'Site · A–Z',
  'site-desc': 'Site · Z–A',
  'supplier-asc': 'Supplier · A–Z',
  'supplier-desc': 'Supplier · Z–A',
}
type PurchaseSort = keyof typeof purchaseSortOptions
export const initialFilter = { destination: 'All' as Destination, site: null as string | null, period: 'Dashboard' as Period,
  day: new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Kolkata' }).format(new Date()), sort: 'date-desc' as PurchaseSort }
type Filter = typeof initialFilter
type Dates = { dateFrom?: string; dateTo?: string }
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })

export function purchaseDates({ period, day }: Filter, dashboard: Dates): Dates {
  if (period === 'Dashboard') return dashboard
  const start = new Date(day + 'T12:00:00')
  const end = new Date(start)
  if (period === 'Weekly') {
    start.setDate(start.getDate() - (start.getDay() + 6) % 7)
    end.setTime(start.getTime())
    end.setDate(start.getDate() + 6)
  }
  if (period === 'Monthly') {
    start.setDate(1)
    end.setMonth(end.getMonth() + 1, 0)
  }
  return { dateFrom: toISO(start), dateTo: toISO(end) }
}

function siteName(row: Row) {
  return row.site_name?.trim().replace(/\s+/g, ' ') || ''
}

function destination(row: Row) {
  return row.purchase_destination?.trim().toLowerCase() || 'unassigned'
}

function compareValues(a: string, b: string, descending: boolean) {
  if (!a || !b) return a ? -1 : b ? 1 : 0
  const result = a < b ? -1 : a > b ? 1 : 0
  return descending ? -result : result
}

export function selectPurchases(items: Row[], filter: Filter, search: string) {
  const term = search.trim().toLowerCase()
  const scoped = items.filter(row =>
    (filter.destination === 'All' || destination(row) === filter.destination.toLowerCase()) &&
    (!term || [row.reference, row.document_number, row.party_name, row.description, row.status,
      row.purchase_destination, row.site_name].some(value => value?.toLowerCase().includes(term))))
  const sites = new Map<string, { name: string; count: number; amount: number; balance: number }>()
  if (filter.destination === 'Site') {
    for (const row of scoped) {
      const name = siteName(row)
      const key = name.toLowerCase()
      const group = sites.get(key) ?? { name, count: 0, amount: 0, balance: 0 }
      group.count++
      group.amount += Number(row.amount)
      group.balance += Number(row.balance)
      sites.set(key, group)
    }
  }
  const rows = filter.site == null ? scoped : scoped.filter(row => siteName(row).toLowerCase() === filter.site)
  const sort = filter.sort
  const value = (row: Row) => sort.startsWith('site') ? siteName(row).toLowerCase()
    : sort.startsWith('supplier') ? (row.party_name || '').trim().toLowerCase() : row.record_date || ''
  const descending = sort.endsWith('desc')
  rows.sort((a, b) => compareValues(value(a), value(b), descending)
    || compareValues(a.record_date || '', b.record_date || '', true) || b.id - a.id)
  return { rows, sites: [...sites.entries()].sort((a, b) => sort.startsWith('site')
    ? compareValues(a[0], b[0], descending) : b[1].balance - a[1].balance) }
}

export function PurchaseControls({ filter, change, dates, selection, search, ready }: {
  filter: Filter; change: (next: Filter) => void; dates: Dates
  selection: ReturnType<typeof selectPurchases>; search: string; ready: boolean
}) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const { rows, sites } = selection
  const period = !dates.dateFrom ? 'All time' : dates.dateFrom === dates.dateTo ? dates.dateFrom : dates.dateFrom + ' to ' + dates.dateTo
  const total = (key: 'amount' | 'paid' | 'balance') => money.format(rows.reduce((sum, r) => sum + Number(r[key]), 0))
  const metrics = [rows.length, total('amount'), total('paid'), total('balance')]

  async function download(format: 'pdf' | 'xlsx') {
    setBusy(format)
    setError('')
    try {
      const query = new URLSearchParams({ destination: filter.destination, search, sort: filter.sort })
      if (filter.site != null) query.set('site', sites.find(([key]) => key === filter.site)?.[1].name ?? '')
      if (dates.dateFrom) query.set('date_from', dates.dateFrom)
      if (dates.dateTo) query.set('date_to', dates.dateTo)
      const blob = await apiFetch<Blob>(`/api/accounts/purchases/report/${format}?${query}`)
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = `Avora-purchases-${filter.site || filter.destination}-${period}.${format}`.replace(/[\\/:*?"<>|]/g, '-')
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 60000)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not download this report.')
    } finally {
      setBusy('')
    }
  }

  const control = 'min-h-11 rounded-lg border border-border bg-background px-3 text-sm focus-visible:ring-2 focus-visible:ring-primary'
  return (
    <Card className="mb-4 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-4 p-4">
        <div role="group" aria-label="Purchase destination" className="flex flex-wrap gap-2">
          {Object.entries(destinations).map(([name, Icon]) => (
            <Button key={name} variant={filter.destination === name ? 'primary' : 'outline'}
              aria-pressed={filter.destination === name} className="min-h-11 gap-2"
              onClick={() => change({ ...filter, destination: name as Destination, site: null })}>
              <Icon aria-hidden="true" className="size-4" />{name}
            </Button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Report period" className={control} value={filter.period}
            onChange={e => change({ ...filter, period: e.target.value as Period })}>
            <option value="Dashboard">Dashboard dates</option>
            <option>Daily</option><option>Weekly</option><option>Monthly</option>
          </select>
          {filter.period !== 'Dashboard' && <input className={control} type="date" aria-label="Date in report period"
            value={filter.day} min="1900-01-01" max="9998-12-31"
            onChange={e => { if (e.target.value && e.target.validity.valid) change({ ...filter, day: e.target.value }) }} />}
          {(['pdf', 'xlsx'] as const).map(format => {
            const Icon = busy === format ? Loader2 : format === 'pdf' ? FileText : FileSpreadsheet
            return <Button variant="outline" key={format} className="min-h-11 gap-2" disabled={!!busy || !ready || !rows.length}
              onClick={() => download(format)} aria-label={format === 'pdf' ? 'Download PDF' : 'Download Excel'}>
              <Icon aria-hidden="true" className={busy === format ? 'size-4 motion-safe:animate-spin' : 'size-4 text-primary'} />
              {format === 'pdf' ? 'PDF' : 'Excel'}
            </Button>
          })}
        </div>
      </div>
      <div className="px-4 pb-4 text-sm text-muted-foreground">
        <div className="flex flex-wrap items-center gap-3">
          <span>Bill dates · {period} · Current balances</span>
          <label className="ml-auto flex items-center gap-2 font-medium">
            Sort by
            <select className={control + ' text-foreground'} value={filter.sort}
              onChange={e => change({ ...filter, sort: e.target.value as PurchaseSort })}>
              {Object.entries(purchaseSortOptions).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
        </div>
        {filter.site != null && <button className="ml-3 min-h-11 font-semibold text-primary underline" onClick={() => change({ ...filter, site: null })}>
          {filter.site || 'Unnamed site'} × Clear site</button>}
        {error && <p role="alert" className="mt-2 text-danger">{error}</p>}
      </div>
      {ready && filter.destination === 'Site' && (
        <div className="max-h-72 overflow-y-auto border-t p-4">
          <p className="mb-3 text-sm font-semibold">Purchases by site</p>
          {!sites.length && <p className="text-sm text-muted-foreground">No site purchases match. Older bills without a destination appear under Unassigned.</p>}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {sites.map(([key, group]) => <button type="button" key={key} aria-pressed={filter.site === key}
              onClick={() => change({ ...filter, site: filter.site === key ? null : key })}
              className="rounded-xl border bg-background p-4 text-left text-sm transition-colors hover:border-primary/60 aria-pressed:border-primary aria-pressed:bg-primary/10 focus-visible:ring-2 focus-visible:ring-primary">
              <span className="mb-2 block break-words font-semibold">{group.name || 'Unnamed site'}</span>
              <span className="flex flex-wrap justify-between gap-2 text-muted-foreground">{group.count} {group.count === 1 ? 'purchase' : 'purchases'} <span className="tabular-nums">{money.format(group.amount)}</span></span>
              <span className="mt-1 flex flex-wrap justify-between gap-2">Pending payables <strong className="tabular-nums text-primary">{money.format(group.balance)}</strong></span>
            </button>)}
          </div>
        </div>
      )}
      <dl aria-live="polite" className="grid grid-cols-2 gap-4 border-t bg-muted/30 p-4 sm:grid-cols-4">
        {['Purchases', 'Purchased', 'Paid', 'Pending payables'].map((label, i) => (
          <div key={label}><dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="mt-1 break-words text-base font-bold tabular-nums">{ready ? metrics[i] : '—'}</dd></div>
        ))}
      </dl>
    </Card>
  )
}
