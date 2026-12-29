import { useEffect, useState } from 'react'
import { apiFetch, ApiError } from '../../lib/api'
import { rangeDates } from '../../lib/dates'
import type { RangeKey } from '../../data/dashboard'

type Register = 'quotations' | 'enquiries' | 'designs' | 'work-confirmed' | 'complaints'
const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const fmtCurrency = (value?: number | null) => value == null ? '—' : currency.format(value)

export function OperationalRegisters({ rangeId, snapshot }: { rangeId: RangeKey; snapshot: object }) {
  const [activeTab, setActiveTab] = useState<Register>('quotations')
  const [page, setPage] = useState(1)
  const [rows, setRows] = useState<any[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    const dates = rangeDates(rangeId)
    const params = new URLSearchParams({ page: String(page) })
    if (dates.dateFrom) params.set('date_from', dates.dateFrom)
    if (dates.dateTo) params.set('date_to', dates.dateTo)
    setLoading(true)
    setRows([])
    setError('')
    setHasMore(false)
    apiFetch<{ items: any[]; has_more: boolean }>(`/api/dashboard/registers/${activeTab}?${params}`)
      .then(data => {
        if (active) { setRows(data.items); setHasMore(data.has_more) }
      })
      .catch(err => {
        if (active) setError(err instanceof ApiError && err.status === 403 ? 'Access restricted.' : 'Unable to load records.')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [activeTab, page, rangeId, snapshot])
  return (
    <section aria-label="Operational registers">
      <h2 className="mb-3 text-section font-semibold">Operational registers</h2>
      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3 mb-4">
        {(
          [
            ['quotations', 'Quotations'],
            ['enquiries', 'Enquiries Register'],
            ['designs', 'Design Tasks'],
            ['work-confirmed', 'Work Confirmed'],
            ['complaints', 'Complaints Register'],
          ] as [Register, string][]
        ).map(([tabKey, label]) => (
          <button
            key={tabKey}
            type="button"
            onClick={() => { setActiveTab(tabKey); setPage(1) }}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
              activeTab === tabKey
                ? 'bg-primary text-primary-foreground'
                : 'bg-card border border-border text-muted-foreground hover:text-foreground'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

        <div className="rounded-xl border border-border bg-card overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-muted/40 text-muted-foreground">
              {activeTab === 'quotations' && (
                <tr>
                  <th className="p-3">Quote No</th>
                  <th className="p-3">Project / Client</th>
                  <th className="p-3">Option</th>
                  <th className="p-3">Rounded Total</th>
                  <th className="p-3">GST Amount</th>
                  <th className="p-3">Grand Total</th>
                  <th className="p-3">Status</th>
                </tr>
              )}
              {activeTab === 'enquiries' && (
                <tr>
                  <th className="p-3">SL No</th>
                  <th className="p-3">Project / Client</th>
                  <th className="p-3">Designer</th>
                  <th className="p-3">Linked Task</th>
                  <th className="p-3">Status</th>
                </tr>
              )}
              {activeTab === 'designs' && (
                <tr>
                  <th className="p-3">Task ID</th>
                  <th className="p-3">Title</th>
                  <th className="p-3">Assignee</th>
                  <th className="p-3">Date</th>
                  <th className="p-3">Priority</th>
                  <th className="p-3">Status</th>
                </tr>
              )}
              {activeTab === 'work-confirmed' && (
                <tr>
                  <th className="p-3">Job Card</th>
                  <th className="p-3">Project / Client</th>
                  <th className="p-3">Confirmed Quote</th>
                  <th className="p-3">Amount</th>
                  <th className="p-3">Production Status</th>
                </tr>
              )}
              {activeTab === 'complaints' && (
                <tr>
                  <th className="p-3">SL No</th>
                  <th className="p-3">Client</th>
                  <th className="p-3">Details</th>
                  <th className="p-3">Rectified By</th>
                  <th className="p-3">Status</th>
                </tr>
              )}
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={7} className="p-6 text-center text-muted-foreground">
                    {error || (loading ? 'Loading records…' : 'No records in this date range.')}
                  </td>
                </tr>
              )}
              {activeTab === 'quotations' &&
                rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/50">
                    <td className="p-3 font-mono font-semibold">
                      {r.quote_no || r.quote_id} (v{r.quote_version ?? 1})
                    </td>
                    <td className="p-3">
                      <div className="font-medium text-foreground">{r.project_name || '—'}</div>
                      <div className="text-muted-foreground">{r.client_name || '—'}</div>
                    </td>
                    <td className="p-3">
                      {r.selected_option_label || `Option ${r.active_option_index + 1}`}
                    </td>
                    <td className="p-3 font-mono">{fmtCurrency(r.source_rounded_total)}</td>
                    <td className="p-3 font-mono">
                      {r.include_tax === false ? 'Excluded' : fmtCurrency(r.source_tax_amount)}
                    </td>
                    <td className="p-3 font-mono font-semibold">
                      {fmtCurrency(r.source_grand_total)}
                    </td>
                    <td className="p-3">
                      {r.source_status} {r.approval_status ? `· ${r.approval_status}` : ''}
                    </td>
                  </tr>
                ))}
              {activeTab === 'enquiries' &&
                rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/50">
                    <td className="p-3 font-mono">#{r.sl_no ?? r.source_pk}</td>
                    <td className="p-3">
                      <div className="font-medium text-foreground">{r.project_name || '—'}</div>
                      <div className="text-muted-foreground">{r.client_name || '—'}</div>
                    </td>
                    <td className="p-3">{r.designer_name || '—'}</td>
                    <td className="p-3 font-mono">
                      {r.linked_task_source_pk ? `Task #${r.linked_task_source_pk}` : '—'}
                    </td>
                    <td className="p-3">{r.source_status || '—'}</td>
                  </tr>
                ))}
              {activeTab === 'designs' &&
                rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/50">
                    <td className="p-3 font-mono">#{r.source_pk}</td>
                    <td className="p-3 font-medium text-foreground">{r.title || '—'}</td>
                    <td className="p-3">{r.assignee_name || r.assignee_source_pk || '—'}</td>
                    <td className="p-3">{r.task_date || '—'}</td>
                    <td className="p-3">{r.priority || '—'}</td>
                    <td className="p-3">{r.source_status || '—'}</td>
                  </tr>
                ))}
              {activeTab === 'work-confirmed' &&
                rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/50">
                    <td className="p-3 font-mono">{r.job_card_no || `#${r.source_pk}`}</td>
                    <td className="p-3">
                      <div className="font-medium text-foreground">{r.project_name || '—'}</div>
                      <div className="text-muted-foreground">{r.client_name || '—'}</div>
                    </td>
                    <td className="p-3 font-mono">{r.confirmed_quotation_no || '—'}</td>
                    <td className="p-3 font-mono">{fmtCurrency(r.quotation_amount)}</td>
                    <td className="p-3">{r.current_workflow_status || r.production_status || '—'}</td>
                  </tr>
                ))}
              {activeTab === 'complaints' &&
                rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/50">
                    <td className="p-3 font-mono">#{r.sl_no ?? r.source_pk}</td>
                    <td className="p-3">{r.client_name || '—'}</td>
                    <td className="p-3 max-w-md truncate">{r.complaint_details || '—'}</td>
                    <td className="p-3">{r.rectified_by || '—'}</td>
                    <td className="p-3">{r.source_status || '—'}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      <div className="mt-3 flex justify-end items-center gap-3 text-xs">
        <button disabled={page === 1 || loading} onClick={() => setPage(page - 1)} className="disabled:opacity-40">Previous</button>
        <span>Page {page}</span>
        <button disabled={!hasMore || loading} onClick={() => setPage(page + 1)} className="disabled:opacity-40">Next</button>
      </div>
    </section>
  )
}
