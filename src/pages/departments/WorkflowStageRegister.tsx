import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Card } from '../../components/ui/Card'
import { Button } from '../../components/ui/Button'
import { enquiryApi, type Enquiry, type SchedulerLedgerEntry } from '../../lib/api'

const formatMoney = (value: string | null | undefined) => value == null ? '—' : Number(value).toLocaleString('en-IN', { style: 'currency', currency: 'INR' })

export function WorkflowStageRegister({ title, stages, dateFrom, dateTo, refresh = 0, financialRows, filter }: {
  title: string
  stages: string
  dateFrom?: string
  dateTo?: string
  refresh?: number
  financialRows?: SchedulerLedgerEntry[] | null
  filter?: 'follow-up'
}) {
  const [records, setRecords] = useState<Enquiry[]>([])
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const pageSize = 20
  useEffect(() => {
    const controller = new AbortController()
    if (!refresh) setLoading(true)
    setError('')
    enquiryApi.list({
      page, page_size: pageSize, date_from: dateFrom, date_to: dateTo, search: search || undefined,
      dashboard_filter: filter === 'follow-up' ? 'workflow-follow-up' : 'workflow:' + stages,
      signal: controller.signal, compact: true,
    }).then(result => {
      if (!controller.signal.aborted) { setRecords(result.items); setTotal(result.total) }
    }).catch((err: unknown) => {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Could not load workflow records.')
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [stages, dateFrom, dateTo, page, search, refresh, filter])

  return (
    <Card className="p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-foreground">{title} ({total})</h3>
        <input aria-label="Search workflow records" className="rounded-md border border-input bg-background px-3 py-2 text-sm" value={search}
          onChange={event => { setPage(1); setSearch(event.target.value) }} placeholder="Search projects or clients" />
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-border text-left text-muted-foreground">
            <th className="py-2 px-2">Enquiry</th><th className="px-2">Project</th><th className="px-2">Client</th>
            <th className="px-2">Stage status</th><th className="px-2">Current workflow</th>
            {financialRows !== undefined && <><th className="px-2">Amount</th><th className="px-2">Paid</th><th className="px-2">Balance</th></>}
          </tr></thead>
          <tbody>
            {loading || error || records.length === 0 ? <tr><td colSpan={financialRows !== undefined ? 8 : 5} className="p-5 text-center text-muted-foreground">{loading ? 'Loading workflow records…' : error || 'No workflow records found.'}</td></tr> : records.map(record => {
              const stageStatuses = stages.split(',').map(stage => record.workflow_stage_statuses?.[stage]).filter(Boolean)
              const ledger = financialRows?.find(row => String(row.id) === record.scheduler_work_id)
              return <tr key={record.id} className="border-b border-border">
                <td className="p-2"><Link className="text-primary hover:underline font-medium" to={'/enquiries/' + record.id}>{record.enquiry_number}</Link></td>
                <td className="p-2">{record.requirement_summary}</td><td className="p-2">{record.customer_name || '—'}</td>
                <td className="p-2">{stageStatuses.join(' · ') || '—'}</td><td className="p-2">{record.source_status || '—'}</td>
                {financialRows !== undefined && !ledger && <td colSpan={3} className="p-2 text-muted-foreground">
                  {record.scheduler_work_id ? 'Job unavailable in this date range' : 'No linked job'}
                </td>}
                {ledger && <><td className="p-2">{formatMoney(ledger.amount)}</td><td className="p-2">{formatMoney(ledger.paid)}</td><td className="p-2">{formatMoney(ledger.balance)}</td></>}
              </tr>
            })}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <Button size="sm" variant="outline" disabled={page === 1 || loading} onClick={() => setPage(value => value - 1)}>Previous</Button>
        <span>Page {page} of {Math.max(1, Math.ceil(total / pageSize))}</span>
        <Button size="sm" variant="outline" disabled={page * pageSize >= total || loading} onClick={() => setPage(value => value + 1)}>Next</Button>
      </div>
    </Card>
  )
}
