import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Search,
  X,
} from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { DEPARTMENT_META, type DepartmentId } from '../../lib/departments'
import {
  getAttentionItems,
  type ApiActionItem,
  type AttentionPriority,
  type PriorityCounts,
} from '../../data/dashboardApi'
import { schedulerEnquiryUrl } from '../../lib/api'
import {
  formatIstDueDate,
  formatOverdueDuration,
  getAttentionRecordPath,
} from '../../lib/attentionNavigation'
import { cn } from '../../lib/cn'

const PRIORITY_STYLES: Record<AttentionPriority, string> = {
  Critical: 'bg-red-500/15 text-red-500 border border-red-500/30',
  High: 'bg-orange-500/15 text-orange-500 border border-orange-500/30',
  Upcoming: 'bg-yellow-500/15 text-yellow-500 border border-yellow-500/30',
}

const DEPARTMENTS: { id: string; label: string }[] = [
  { id: 'all', label: 'All departments' },
  { id: 'enquiries', label: 'Enquiries' },
  { id: 'designs', label: 'Designs' },
  { id: 'quotations', label: 'Quotations' },
  { id: 'production', label: 'Production' },
  { id: 'accounts', label: 'Accounts' },
  { id: 'feedback', label: 'Feedback' },
]

const PRIORITIES: ('all' | AttentionPriority)[] = ['all', 'Critical', 'High', 'Upcoming']

export function UrgentAttentionModal({
  open,
  onClose,
  initialPriority = 'all',
  initialCounts,
  initialUnavailableSources = [],
}: {
  open: boolean
  onClose: () => void
  initialPriority?: 'all' | AttentionPriority
  initialCounts?: PriorityCounts
  initialUnavailableSources?: string[]
}) {
  const navigate = useNavigate()
  const [department, setDepartment] = useState<string>('all')
  const [priority, setPriority] = useState<'all' | AttentionPriority>(initialPriority)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const pageSize = 20

  const [items, setItems] = useState<ApiActionItem[]>([])
  const [total, setTotal] = useState(0)
  const [counts, setCounts] = useState<PriorityCounts>(
    initialCounts || { critical: 0, high: 0, upcoming: 0 },
  )
  const [unavailableSources, setUnavailableSources] = useState<string[]>(initialUnavailableSources)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (open) {
      setPriority(initialPriority)
      setPage(1)
    }
  }, [open, initialPriority])

  const loadItems = useCallback(
    (signal?: AbortSignal) => {
      if (!open) return
      setLoading(true)
      setError('')
      getAttentionItems({
        page,
        pageSize,
        department,
        priority,
        search,
        signal,
      })
        .then((res) => {
          if (signal?.aborted) return
          setItems(res.items)
          setTotal(res.total)
          setCounts(res.counts)
          setUnavailableSources(res.unavailable_sources || [])
        })
        .catch((err: unknown) => {
          if (signal?.aborted) return
          setError(err instanceof Error ? err.message : 'Unable to load urgent attention items.')
        })
        .finally(() => {
          if (!signal?.aborted) setLoading(false)
        })
    },
    [open, page, pageSize, department, priority, search],
  )

  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    loadItems(controller.signal)
    const timer = window.setInterval(() => {
      if (!document.hidden) loadItems()
    }, 30000)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [open, loadItems])

  if (!open) return null

  const totalAlerts = counts.critical + counts.high + counts.upcoming
  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 backdrop-blur-xs p-3 sm:p-6"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Urgent Attention Centre"
    >
      <div
        className="flex flex-col w-full max-w-6xl max-h-[90vh] rounded-xl border border-border bg-card shadow-float overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="flex items-center gap-3">
            <span className="grid size-9 place-items-center rounded-lg bg-danger-soft text-danger">
              <AlertTriangle className="size-4" />
            </span>
            <div>
              <div className="flex items-center gap-2.5 flex-wrap">
                <h2 className="text-base font-bold text-foreground">
                  Urgent Attention Centre ({totalAlerts})
                </h2>
                <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-red-500/15 text-red-500">
                  Critical: {counts.critical}
                </span>
                <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-orange-500/15 text-orange-500">
                  High: {counts.high}
                </span>
                <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold bg-yellow-500/15 text-yellow-500">
                  Upcoming: {counts.upcoming}
                </span>
              </div>
              <p className="text-xs text-muted-foreground mt-0.5">
                Live company-wide action centre across all departments (IST deadlines, auto-refreshes every 30s)
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => loadItems()} disabled={loading}>
              <RefreshCw className={cn('size-3.5 mr-1.5', loading && 'animate-spin')} />
              Refresh
            </Button>
            <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close">
              <X className="size-4" />
            </Button>
          </div>
        </div>

        {/* Source Warning */}
        {unavailableSources.length > 0 && (
          <div
            role="alert"
            className="mx-5 mt-3 rounded-lg border border-warning/40 bg-warning-soft/40 px-3.5 py-2 text-xs text-warning flex items-center gap-2"
          >
            <AlertTriangle className="size-4 shrink-0" />
            <span>
              Live data unavailable for: <strong>{unavailableSources.join(', ')}</strong>. Some alerts may be incomplete.
            </span>
          </div>
        )}

        {/* Filters */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3 bg-muted/20">
          <div className="relative flex-1 min-w-[220px] max-w-md">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <input
              type="search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setPage(1)
              }}
              placeholder="Search client, project, issue, reference, owner…"
              className="w-full h-8 pl-8 pr-3 text-xs rounded-md bg-background border border-border focus:outline-none focus:ring-1 focus:ring-primary text-foreground placeholder:text-muted-foreground"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="attention-dept-filter" className="sr-only">Filter by department</label>
            <select
              id="attention-dept-filter"
              value={department}
              onChange={(e) => {
                setDepartment(e.target.value)
                setPage(1)
              }}
              className="h-8 rounded-md border border-border bg-background px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            >
              {DEPARTMENTS.map((dept) => (
                <option key={dept.id} value={dept.id}>
                  {dept.label}
                </option>
              ))}
            </select>

            <div className="flex items-center gap-1">
              {PRIORITIES.map((prio) => (
                <button
                  key={prio}
                  type="button"
                  onClick={() => {
                    setPriority(prio)
                    setPage(1)
                  }}
                  className={cn(
                    'px-2.5 py-1 rounded-md text-xs font-semibold transition-colors cursor-pointer',
                    priority === prio
                      ? 'bg-primary text-primary-foreground'
                      : 'bg-background border border-border text-muted-foreground hover:text-foreground',
                  )}
                >
                  {prio === 'all' ? 'All priorities' : prio}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Table */}
        <div className="flex-1 overflow-auto px-5 py-3">
          {error ? (
            <div className="py-10 text-center text-xs text-danger">{error}</div>
          ) : loading && items.length === 0 ? (
            <div className="py-10 text-center text-xs text-muted-foreground">Loading live alerts…</div>
          ) : items.length === 0 ? (
            <div className="py-10 text-center text-xs text-muted-foreground">
              No unresolved alerts match your current filters.
            </div>
          ) : (
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2.5 pr-3 font-semibold whitespace-nowrap">Priority</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Issue / Reference</th>
                  <th className="py-2.5 px-3 font-semibold">Client / Project</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Department</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Responsible</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Due Date</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Overdue / Status</th>
                  <th className="py-2.5 pl-3 font-semibold text-right whitespace-nowrap">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((item) => {
                  const deptLabel = DEPARTMENT_META[item.department_id as DepartmentId]?.label || item.department_id
                  const prio = item.priority || 'High'
                  return (
                    <tr key={item.key} className="hover:bg-muted/30 transition-colors">
                      <td className="py-2.5 pr-3 whitespace-nowrap align-top">
                        <span className={cn('inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold', PRIORITY_STYLES[prio])}>
                          {prio}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 align-top">
                        <p className="font-semibold text-foreground">{item.title}</p>
                        <p className="font-mono text-[11px] text-primary mt-0.5">{item.reference}</p>
                      </td>
                      <td className="py-2.5 px-3 align-top max-w-xs">
                        <p className="font-medium text-foreground truncate" title={item.client || '—'}>
                          {item.client || '—'}
                        </p>
                        <p className="text-[11px] text-muted-foreground truncate" title={item.project || '—'}>
                          {item.project || '—'}
                        </p>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap align-top text-foreground">
                        {deptLabel}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap align-top text-muted-foreground">
                        {item.owner || 'Unassigned'}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap align-top font-mono text-[11px] text-muted-foreground">
                        {formatIstDueDate(item.due)}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap align-top">
                        <span
                          className={cn(
                            'font-semibold',
                            prio === 'Critical' ? 'text-red-500' : prio === 'High' ? 'text-orange-500' : 'text-yellow-500',
                          )}
                        >
                          {formatOverdueDuration(item)}
                        </span>
                      </td>
                      <td className="py-2.5 pl-3 text-right whitespace-nowrap align-top">
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            variant="outline"
                            size="sm"
                            className="h-7 text-xs"
                            onClick={() => {
                              onClose()
                              navigate(getAttentionRecordPath(item))
                            }}
                          >
                            Open
                          </Button>
                          {item.enquiry_id && (
                            <a
                              href={schedulerEnquiryUrl(item.enquiry_id)}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="Open in Designer Scheduler"
                              className="inline-flex items-center justify-center h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-muted/40"
                            >
                              <ArrowUpRight className="size-3.5" />
                            </a>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Footer / Pagination */}
        <div className="flex items-center justify-between border-t border-border px-5 py-3 text-xs text-muted-foreground bg-muted/20">
          <span>
            Showing {total === 0 ? 0 : (page - 1) * pageSize + 1}–{Math.min(page * pageSize, total)} of {total} matching alerts
          </span>
          {totalPages > 1 && (
            <div className="flex items-center gap-1.5">
              <Button
                variant="outline"
                size="sm"
                disabled={page === 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="h-7 px-2 text-xs"
              >
                <ChevronLeft className="size-3.5 mr-1" />
                Prev
              </Button>
              <span className="px-2 font-medium text-foreground">
                {page} / {totalPages}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page === totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="h-7 px-2 text-xs"
              >
                Next
                <ChevronRight className="size-3.5 ml-1" />
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
