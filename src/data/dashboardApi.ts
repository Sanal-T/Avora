import {
  departments,
  departmentsByRange,
  type Department,
  type RangeKey,
  type DepartmentDetail,
} from './dashboard'
import { apiFetch } from '../lib/api'
import { onDataMutation } from '../lib/cache'
import { rangeDates } from '../lib/dates'

type ApiMetric = { label: string; value: string }

type ApiSummary = {
  id: string
  name: string
  primary_value: string
  primary_label: string
  metrics: ApiMetric[]
  trend: string
}

export type AttentionPriority = 'Critical' | 'High' | 'Upcoming'

export type PriorityCounts = {
  critical: number
  high: number
  upcoming: number
}

export type ApiSnapshot = {
  active_pipeline_value: string
  open_work_count: number
  needs_attention_count: number
  attention_counts?: PriorityCounts
}

export type ApiActionItem = {
  key: string
  department_id: string
  title: string
  description: string
  reference: string
  client: string
  project: string
  owner: string
  status: string
  enquiry_id: string | null
  due: string | null
  opened: string | null
  priority: AttentionPriority | null
  date_label: string | null
  event_date: string | null
  remarks?: string
  editable: boolean
}

export type AttentionItemsResponse = {
  total: number
  page: number
  page_size: number
  counts: PriorityCounts
  department_counts: Record<string, number>
  items: ApiActionItem[]
  unavailable_sources: string[]
}

export type AttentionDatesResponse = {
  items: ApiActionItem[]
  unavailable_sources: string[]
}

export type ApiActivityItem = {
  title: string
  category: string
  time_ago: string
}

export type DashboardOverviewResponse = {
  source: string
  departments: Department[]
  snapshot?: ApiSnapshot
  actionItems?: ApiActionItem[]
  attentionCounts?: PriorityCounts
  unavailableSources?: string[]
  recentActivities?: ApiActivityItem[]
  /** Per-department detail stats. The live API does not provide these yet, so callers fall back to mock details. */
  details?: Record<string, DepartmentDetail>
}

const toDepartment = (summary: ApiSummary): Department => {
  const local = departments.find((d) => d.id === summary.id)
  return {
    id: summary.id,
    name: summary.name || local?.name || summary.id,
    icon: local?.icon || '◌',
    accent: local?.accent || 'blue',
    primary: summary.primary_value,
    primaryLabel: summary.primary_label,
    metrics: summary.metrics.map((m) => [m.label, m.value]),
    description: local?.description || '',
    trend: summary.trend,
  }
}

export function inferRange(dateFrom?: string, dateTo?: string, rangeId?: string): RangeKey {
  if (rangeId === '7d' || rangeId === '30d' || rangeId === 'month' || rangeId === 'all') {
    return rangeId
  }
  if (!dateFrom && !dateTo) return 'all'
  if (!dateFrom || !dateTo) return '30d'
  const from = new Date(dateFrom).getTime()
  const to = new Date(dateTo).getTime()
  const diffDays = Math.round(Math.abs(to - from) / (1000 * 60 * 60 * 24))
  if (diffDays <= 8) return '7d'
  if (diffDays <= 22) return 'month'
  return '30d'
}

/** Empty overview fallback when the live API is unreachable. */
export function getEmptyOverview(range: RangeKey): DashboardOverviewResponse {
  return {
    source: 'database',
    departments: departmentsByRange[range],
    snapshot: {
      active_pipeline_value: '₹0',
      open_work_count: 0,
      needs_attention_count: 0,
    },
    actionItems: [],
    recentActivities: [],
    details: {},
  }
}
export const getMockOverview = getEmptyOverview

interface CachedOverview {
  data: DashboardOverviewResponse
  timestamp: number
}

const overviewCache = new Map<string, CachedOverview>()
const inFlightOverviewRequests = new Map<string, Promise<DashboardOverviewResponse>>()
const CACHE_TTL_MS = 60_000 // 60 seconds TTL

onDataMutation(() => {
  inFlightOverviewRequests.clear()
  overviewCache.clear()
})

export function clearOverviewCache(): void {
  overviewCache.clear()
}

export function getCachedOverview(rangeId: RangeKey): DashboardOverviewResponse | null {
  const cached = overviewCache.get(`${rangeId}::`)
  if (cached && Date.now() - cached.timestamp < CACHE_TTL_MS) {
    return cached.data
  }
  return null
}

export async function getDashboardOverview({
  dateFrom,
  dateTo,
  rangeId,
  forceRefresh = false,
}: { dateFrom?: string; dateTo?: string; rangeId?: string; forceRefresh?: boolean } = {}): Promise<DashboardOverviewResponse> {
  const selectedRange = inferRange(dateFrom, dateTo, rangeId)
  const cacheKey = `${selectedRange}:${dateFrom || ''}:${dateTo || ''}`

  // Return cached result immediately if valid and not forcing a refresh
  if (!forceRefresh) {
    const cached = overviewCache.get(cacheKey)
    if (cached && Date.now() - cached.timestamp < CACHE_TTL_MS) {
      return cached.data
    }
  }

  // Deduplicate concurrent in-flight requests for the same range
  const existingPromise = inFlightOverviewRequests.get(cacheKey)
  if (existingPromise && !forceRefresh) {
    return existingPromise
  }

  let effectiveFrom = dateFrom
  let effectiveTo = dateTo
  if (!effectiveFrom && !effectiveTo && rangeId) {
    const dates = rangeDates(selectedRange)
    effectiveFrom = dates.dateFrom
    effectiveTo = dates.dateTo
  }

  const parameters = new URLSearchParams()
  if (effectiveFrom) parameters.set('date_from', effectiveFrom)
  if (effectiveTo) parameters.set('date_to', effectiveTo)

  const url = `/api/dashboard/overview${parameters.size ? `?${parameters.toString()}` : ''}`
  
  const fetchPromise = (async () => {
    const overview = await apiFetch<any>(url)
    if (!overview?.snapshot || !Array.isArray(overview.departments)) {
      throw new Error('Invalid dashboard overview')
    }
    const result: DashboardOverviewResponse = {
      source: overview.source || 'database',
      departments: overview.departments.map(toDepartment),
      snapshot: overview.snapshot,
      actionItems: overview.action_items || [],
      attentionCounts: overview.attention_counts || overview.snapshot?.attention_counts,
      unavailableSources: overview.unavailable_sources || [],
      recentActivities: overview.recent_activities,
    }
    overviewCache.set(cacheKey, { data: result, timestamp: Date.now() })
    return result
  })()

  inFlightOverviewRequests.set(cacheKey, fetchPromise)
  try {
    return await fetchPromise
  } finally {
    if (inFlightOverviewRequests.get(cacheKey) === fetchPromise) inFlightOverviewRequests.delete(cacheKey)
  }
}

export async function getAttentionItems({
  page = 1,
  pageSize = 25,
  department,
  priority,
  search,
  signal,
}: {
  page?: number
  pageSize?: number
  department?: string
  priority?: string
  search?: string
  signal?: AbortSignal
} = {}): Promise<AttentionItemsResponse> {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  })
  if (department && department !== 'all') params.set('department', department)
  if (priority && priority !== 'all') params.set('priority', priority)
  if (search && search.trim()) params.set('search', search.trim())
  return apiFetch<AttentionItemsResponse>(`/api/dashboard/attention-items?${params.toString()}`, { signal })
}

export async function getAttentionDates({
  department,
  signal,
}: {
  department?: string
  signal?: AbortSignal
} = {}): Promise<AttentionDatesResponse> {
  const params = new URLSearchParams()
  if (department && department !== 'all') params.set('department', department)
  return apiFetch<AttentionDatesResponse>(
    `/api/dashboard/attention-dates${params.size ? `?${params.toString()}` : ''}`,
    { signal },
  )
}

export function saveFollowUpRemarks(recordKey: string, remarks: string) {
  return apiFetch<{ remarks: string }>('/api/dashboard/follow-up-remarks', {
    method: 'PUT',
    body: JSON.stringify({ record_key: recordKey, remarks }),
  })
}

export async function saveAttentionDate(
  recordKey: string,
  eventDate: string | null,
): Promise<{ record_key: string; event_date: string | null }> {
  return apiFetch<{ record_key: string; event_date: string | null }>('/api/dashboard/attention-dates', {
    method: 'PUT',
    body: JSON.stringify({ record_key: recordKey, event_date: eventDate || null }),
  })
}
