import { useEffect, useState } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { Card } from '../../../components/ui/Card'
import { type SchedulerLedger, type SchedulerLedgerEntry } from '../../../lib/api'
import { getAttentionDates, saveAttentionDate, type ApiActionItem } from '../../../data/dashboardApi'
import { toast } from '../../../lib/toast'

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const formatAmount = (value: string | null) => value === null ? '—' : money.format(Number(value))
const STATUS_LABELS: Record<string, string> = {
  advance_pending: 'Advance pending',
  advance_paid: 'Advance paid',
  partially_billed: 'Partially billed',
  fully_paid: 'Fully paid',
  pending: 'Pending',
  partial: 'Partially paid',
  paid: 'Paid',
}

export function SchedulerLedgerTable({ ledger, refresh, items, error, search, setSearch }: {
  ledger: SchedulerLedger; refresh: number; items: SchedulerLedgerEntry[] | null; error: string; search: string; setSearch: (value: string) => void
}) {
  const [dueDates, setDueDates] = useState<Record<string, ApiActionItem>>({})
  const [savingKey, setSavingKey] = useState<string | null>(null)
  const isPurchases = ledger === 'purchases'
  const isBilling = ledger === 'billing'
  const isWorkConfirmed = ledger === 'work-confirmed'

  useEffect(() => {
    const request = new AbortController()
    if (isWorkConfirmed) {
      getAttentionDates({ department: 'accounts', signal: request.signal })
        .then((res) => {
          if (request.signal.aborted) return
          const map: Record<string, ApiActionItem> = {}
          for (const entry of res.items) map[entry.key] = entry
          setDueDates(map)
        })
        .catch(() => {})
    }
    return () => request.abort()
  }, [refresh, isWorkConfirmed])

  const handleDueDateChange = async (recordKey: string, nextDate: string) => {
    setSavingKey(recordKey)
    try {
      await saveAttentionDate(recordKey, nextDate || null)
      setDueDates((prev) => ({
        ...prev,
        [recordKey]: {
          ...prev[recordKey],
          event_date: nextDate || null,
        },
      }))
      toast.success('Payment due date saved', nextDate ? `Set to ${nextDate}` : 'Date cleared')
    } catch (err: unknown) {
      toast.error('Failed to save due date', err instanceof Error ? err.message : 'Permission denied')
    } finally {
      setSavingKey(null)
    }
  }

  const term = search.trim().toLowerCase()
  const rows = isPurchases ? items ?? [] : (items || []).filter((row) => !term || [
    row.reference, row.document_number, row.party_name, row.description, row.status, row.purchase_destination, row.site_name,
  ]
    .some((value) => value?.toLowerCase().includes(term)))
  const schedulerOrigin = import.meta.env.VITE_SCHEDULER_URL || `http://${window.location.hostname}:5050`

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b p-4">
        <label htmlFor="scheduler-ledger-search" className="sr-only">Search Scheduler records</label>
        <input
          id="scheduler-ledger-search"
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={isPurchases ? 'Search vendor, purchase, invoice, site or store' : isBilling ? 'Search customer, project or document' : 'Search customer, project or quote'}
          className="min-h-11 w-full max-w-sm rounded-md border bg-background px-3 py-2 text-sm"
        />
      </div>
      {error ? (
        <p role="alert" className="p-6 text-sm text-rose-500">{error}</p>
      ) : !items ? (
        <p role="status" className="p-6 text-sm text-muted-foreground">Loading Scheduler records…</p>
      ) : rows.length === 0 ? (
        <p className="p-6 text-sm text-muted-foreground">No matching Scheduler records.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3">{isPurchases ? 'Purchase' : 'Job card'}</th>
                <th className="px-4 py-3">{isPurchases ? 'Vendor / Item' : 'Customer / Project'}</th>
                {isPurchases && <>
                  <th className="whitespace-nowrap px-4 py-3">Site / Store</th>
                  <th className="whitespace-nowrap px-4 py-3">Site Name</th>
                </>}
                <th className="px-4 py-3">{isPurchases ? 'Vendor invoice' : isBilling ? 'Document number' : 'Quotation'}</th>
                <th className="px-4 py-3">{isPurchases || isBilling ? 'Bill date' : 'Job card date'}</th>
                {(isPurchases || isWorkConfirmed) && <th className="px-4 py-3">Due date</th>}
                <th className="px-4 py-3 text-right">{isPurchases || isBilling ? 'Amount' : 'Quote amount'}</th>
                {!isBilling && <th className="px-4 py-3 text-right">{isPurchases ? 'Paid' : 'Advance received'}</th>}
                {!isBilling && <th className="px-4 py-3 text-right">Balance</th>}
                <th className="px-4 py-3">{isBilling ? 'Document type' : 'Status'}</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((row) => (
                <tr key={`${row.id}:${row.document_index ?? ''}`} className="hover:bg-muted/20">
                  <td className="whitespace-nowrap px-4 py-3">
                    <a
                      href={new URL(`/accounts/${isBilling ? 'work-confirmed' : ledger}?record=${row.id}`, schedulerOrigin).href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium text-primary hover:underline"
                    >
                      {row.reference?.trim() || `#${row.id}`} <ArrowUpRight className="inline size-3" aria-hidden="true" />
                    </a>
                  </td>
                  <td className="px-4 py-3">
                    <p className="font-medium">{row.party_name}</p>
                    {row.description && <p className="text-xs text-muted-foreground">{row.description}</p>}
                  </td>
                  {isPurchases && <>
                    <td className="px-4 py-3">{row.purchase_destination || '—'}</td>
                    <td className="max-w-56 break-words px-4 py-3">{row.site_name || '—'}</td>
                  </>}
                  <td className="px-4 py-3">{row.document_number || '—'}</td>
                  <td className="whitespace-nowrap px-4 py-3">{row.record_date || '—'}</td>
                  {isPurchases && <td className="whitespace-nowrap px-4 py-3">{row.due_date || '—'}</td>}
                  {isWorkConfirmed && (() => {
                    const key = `work-confirmed:${row.id}`
                    const meta = dueDates[key]
                    const isUnsettled = (Number(row.balance) || 0) > 0 && !['paid', 'settled', 'cancelled', 'fully paid'].includes((row.status || '').toLowerCase())
                    return (
                      <td className="whitespace-nowrap px-4 py-3">
                        {meta?.editable && isUnsettled ? (
                          <input
                            type="date"
                            aria-label={`Customer payment due date for ${row.reference || row.id}`}
                            value={meta.event_date || ''}
                            disabled={savingKey === key}
                            onChange={(e) => handleDueDateChange(key, e.target.value)}
                            className="h-7 rounded border border-border bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                          />
                        ) : (
                          <span>{meta?.event_date || row.due_date || '—'}</span>
                        )}
                      </td>
                    )
                  })()}
                  <td className="px-4 py-3 text-right tabular-nums">{formatAmount(row.amount)}</td>
                  {!isBilling && <td className="px-4 py-3 text-right tabular-nums">{formatAmount(row.paid)}</td>}
                  {!isBilling && <td className="px-4 py-3 text-right font-medium tabular-nums">{formatAmount(row.balance)}</td>}
                  <td className="whitespace-nowrap px-4 py-3">{row.status ? (STATUS_LABELS[row.status] || row.status) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
