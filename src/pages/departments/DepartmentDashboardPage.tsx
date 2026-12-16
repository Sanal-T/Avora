import { useState, useEffect, useMemo, useRef } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  ArrowLeft,
  Plus,
  ArrowUpRight,
  AlertTriangle,
  Check,
  Search,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Ban,
} from 'lucide-react'
import { PageContainer, PageHeader } from '../../components/shared/PageHeader'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { StatusBadge } from '../../components/shared/StatusBadge'
import { DEPARTMENT_META, type DepartmentId } from '../../lib/departments'
import type { RangeKey } from '../../data/dashboard'
import { cn } from '../../lib/cn'
import { rangeDates, toISO } from '../../lib/dates'
import { fetchProductionSlots, type ProductionSlot } from '../../data/productionSlots'
import { AllocateSlotModal } from './production/AllocateSlotModal'
import {
  apiFetch,
  enquiryApi,
  designApi,
  quotationApi,
  productionApi,
  schedulerEnquiryUrl,
  feedbackApi,
  filesApi,
  type ConfirmedProductionRecord,
  type Quotation,
  type QuotationEnquiry,
} from '../../lib/api'
import { getCachedData, invalidateCache, setCachedData } from '../../lib/cache'
import { getAttentionDates, saveAttentionDate, saveFollowUpRemarks, type ApiActionItem } from '../../data/dashboardApi'
import { toast } from '../../lib/toast'

interface DashboardRecord {
  id: string
  code: string
  title: string
  clientName?: string
  subtitle?: string
  status: string
  date?: string
  budget?: string
  assignedTo?: string
  qualifiedBy?: string
  priority?: string
  siteLocation?: string
  approvalStatus?: string
  dropReason?: string
  sourceStatus?: string
  link?: string
  schedulerLink?: string
  addedAt?: string | null
}

const productionAddedTime = new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Kolkata',
})

function normalizeFilterKey(label: string): string {
  const l = label.toLowerCase()
  if (l.includes('total') || l.includes('all')) return 'all'
  if (l.includes('qualif')) return 'qualified'
  if (l.includes('pend')) return 'pending'
  if (l.includes('convert')) return 'converted'
  if (l.includes('approv')) return 'approved'
  if (l.includes('complet')) return 'completed'
  if (l.includes('drop')) return 'dropped'
  if (l.includes('progress')) return 'in_progress'
  if (l.includes('active')) return 'active'
  if (l.includes('delay')) return 'delayed'
  if (l.includes('await')) return 'awaiting'
  if (l.includes('receiv')) return 'received'
  if (l.includes('avail')) return 'available'
  if (l.includes('assign')) return 'assigned'
  return l.replace(/\s+/g, '_')
}

interface CachedDepartmentRecords {
  records: DashboardRecord[]
  total?: number
  rawQuotations?: Quotation[]
  rawFeedback?: any[]
  feedbackFiles?: Record<string, { id: string; file_name: string }[]>
  rawProduction?: any[]
}

export function DepartmentDashboardPage({
  departmentId,
  rangeId,
  onOpenCreate,
}: {
  departmentId: DepartmentId
  rangeId: RangeKey
  onOpenCreate: () => void
}) {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const meta = DEPARTMENT_META[departmentId]
  const Icon = meta.icon

  const focusedDesign = departmentId === 'designs' ? searchParams.get('focus') : null
  const { dateFrom, dateTo } = rangeDates(focusedDesign ? 'all' : rangeId)
  const summaryCacheKey = `dept-summary:${departmentId}:${rangeId}:${dateFrom || ''}:${dateTo || ''}`
  const [selectedFilter, setSelectedFilter] = useState<string>(() => searchParams.get('status') || 'all')
  const [searchQuery, setSearchQuery] = useState(() => focusedDesign || searchParams.get('search') || '')
  const [page, setPage] = useState(1)
  const pageSize = 10
  const pagedRegister = ['enquiries', 'designs', 'quotations', 'production', 'feedback'].includes(departmentId)
  const [searchTerm, setSearchTerm] = useState(searchQuery.trim())
  useEffect(() => {
    const timer = window.setTimeout(() => setSearchTerm(searchQuery.trim()), 180)
    return () => window.clearTimeout(timer)
  }, [searchQuery])
  useEffect(() => setPage(1), [dateFrom, dateTo, departmentId])

  const [feedbackTab, setFeedbackTab] = useState<'all' | 'Interior' | 'Exterior' | 'Signage'>('all')
  const viewCacheKey = JSON.stringify([searchParams.get('tab'), feedbackTab])
  const recordsCacheKey = `dept-records:${departmentId}:${dateFrom || ''}:${dateTo || ''}:${pagedRegister ? JSON.stringify([page, selectedFilter, searchTerm, focusedDesign, viewCacheKey]) : ''}`

  const initialSummary = getCachedData<any>(summaryCacheKey)
  const initialRecords = getCachedData<CachedDepartmentRecords>(recordsCacheKey)

  const [liveSummary, setLiveSummary] = useState<{
    id: string
    name: string
    primary_value: string
    primary_label: string
    metrics: { label: string; value: string }[]
    trend: string
  } | null>(initialSummary)

  const [serverTotal, setServerTotal] = useState(initialRecords?.total)
  const [records, setRecords] = useState<DashboardRecord[]>(initialRecords?.records || [])
  const [rawQuotations, setRawQuotations] = useState<Quotation[]>(initialRecords?.rawQuotations || [])
  const [quotationTab, setQuotationTab] = useState<'overview' | 'follow_up' | 'sent_to_production' | 'sent_to_customer'>(() => {
    const t = searchParams.get('tab')
    return t === 'follow_up' || t === 'sent_to_production' || t === 'sent_to_customer' ? t : 'overview'
  })
  const [productionEnquiries, setProductionEnquiries] = useState<ConfirmedProductionRecord[]>([])
  const [loadingProductionEnquiries, setLoadingProductionEnquiries] = useState(false)
  const [productionEnquiryError, setProductionEnquiryError] = useState(false)
  const showSentToProduction = departmentId === 'quotations' && quotationTab === 'sent_to_production'
  const showSentToCustomer = departmentId === 'quotations' && quotationTab === 'sent_to_customer'
  const showConverted = departmentId === 'quotations' && quotationTab === 'overview' && selectedFilter === 'converted'
  const [customerEnquiries, setCustomerEnquiries] = useState<QuotationEnquiry[]>([])
  const [confirmedEnquiries, setConfirmedEnquiries] = useState<DashboardRecord[]>([])
  const [customerLoadState, setCustomerLoadState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [rawFeedback, setRawFeedback] = useState<any[]>(initialRecords?.rawFeedback || [])
  const [feedbackFiles, setFeedbackFiles] = useState<Record<string, { id: string; file_name: string }[]>>(
    initialRecords?.feedbackFiles || {},
  )
  const [rawProduction, setRawProduction] = useState<any[]>(initialRecords?.rawProduction || [])
  const designTab = searchParams.get('tab') === 'dropped' ? 'dropped' : 'overview'
  const showDroppedDesigns = departmentId === 'designs' && designTab === 'dropped'
  const productionTab = searchParams.get('tab') === 'calendar' ? 'calendar' : 'overview'
  const [scheduleDate, setScheduleDate] = useState('')
  const [calendarMonth, setCalendarMonth] = useState<Date>(() => new Date())
  const showProductionCalendar = departmentId === 'production' && productionTab === 'calendar'
  const [calendarJobs, setCalendarJobs] = useState<ConfirmedProductionRecord[]>([])
  const [calendarSlots, setCalendarSlots] = useState<ProductionSlot[]>([])
  const [calendarLoading, setCalendarLoading] = useState(true)
  const [calendarError, setCalendarError] = useState(false)
  const [showScheduledJobs, setShowScheduledJobs] = useState(false)
  const [selectedCalendarJob, setSelectedCalendarJob] = useState<ConfirmedProductionRecord>()
  const [editingCalendarSlot, setEditingCalendarSlot] = useState<ProductionSlot | null>(null)
  const [registerLoading, setLoadingRecords] = useState(!initialRecords)
  const loadingRecords = showConverted ? customerLoadState === 'loading' : registerLoading
  const refreshingRecords = showSentToCustomer ? customerLoadState === 'loading' : loadingRecords || (showSentToProduction && loadingProductionEnquiries)
  const [registerError, setLoadError] = useState<string | null>(null)
  const loadError = showConverted
    ? (customerLoadState === 'error' ? 'Could not load Work Confirmed enquiries.' : null)
    : registerError
  const [refreshTrigger, setRefreshTrigger] = useState(0)
  const [attentionMessage, setAttentionMessage] = useState('Loading follow-ups…')
  const [attentionDates, setAttentionDates] = useState<ApiActionItem[]>([])
  const [savingAttentionKey, setSavingAttentionKey] = useState<string | null>(null)
  const handledRefreshRef = useRef(0)

  useEffect(() => {
    const q = focusedDesign || searchParams.get('search')
    if (q !== null) {
      setSearchQuery(q)
      setPage(1)
    }
    const t = searchParams.get('tab')
    if (departmentId === 'quotations' && (t === 'overview' || t === 'follow_up' || t === 'sent_to_production' || t === 'sent_to_customer')) {
      setQuotationTab(t)
    }
  }, [searchParams, departmentId])

  useEffect(() => {
    if (departmentId !== 'designs' && departmentId !== 'quotations') {
      setAttentionDates([])
      return
    }
    const controller = new AbortController()
    setAttentionMessage('Loading follow-ups…')
    getAttentionDates({ department: departmentId, signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted) return
        setAttentionDates(res.items)
        setAttentionMessage(res.unavailable_sources?.length ? 'Some follow-up sources are unavailable.' : '')
      })
      .catch(() => {
        if (controller.signal.aborted) return
        setAttentionDates([])
        setAttentionMessage('Unable to load follow-ups. Try Refresh.')
      })
    return () => controller.abort()
  }, [departmentId, refreshTrigger])

  const handleSaveAttentionDate = async (recordKey: string, nextDate: string) => {
    setSavingAttentionKey(recordKey)
    try {
      await saveAttentionDate(recordKey, nextDate || null)
      setAttentionDates((prev) =>
        prev.map((item) => (item.key === recordKey ? { ...item, event_date: nextDate || null } : item)),
      )
      toast.success('Date saved', nextDate ? `Updated to ${nextDate}` : 'Date cleared')
    } catch (err: unknown) {
      toast.error('Unable to save date', err instanceof Error ? err.message : 'Permission denied')
    } finally {
      setSavingAttentionKey(null)
    }
  }

  useEffect(() => {
    if (!showProductionCalendar) return
    let active = true
    setCalendarLoading(true)
    setCalendarError(false)
    Promise.all([productionApi.listConfirmedWork(), fetchProductionSlots()])
      .then(([jobs, slots]) => {
        if (!active) return
        setCalendarJobs(jobs)
        setCalendarSlots(slots)
      })
      .catch(() => { if (active) setCalendarError(true) })
      .finally(() => { if (active) setCalendarLoading(false) })
    return () => { active = false }
  }, [showProductionCalendar, refreshTrigger])

  useEffect(() => {
    if (departmentId !== 'production' && departmentId !== 'quotations') return
    const refreshWhenVisible = () => {
      if (document.visibilityState === 'visible') setRefreshTrigger((prev) => prev + 1)
    }
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => document.removeEventListener('visibilitychange', refreshWhenVisible)
  }, [departmentId])

  useEffect(() => {
    if (departmentId !== 'quotations' || (quotationTab !== 'overview' && !showSentToCustomer)) return
    const controller = new AbortController()
    setCustomerLoadState('loading')
    setCustomerEnquiries([])
    setConfirmedEnquiries([])
    enquiryApi.listQuotationEnquiries(dateFrom, dateTo, controller.signal)
      .then((items) => {
        if (controller.signal.aborted) return
        const confirmed: DashboardRecord[] = []
        const sent: QuotationEnquiry[] = []
        for (const item of items) {
          if (item.source_status?.trim().toLowerCase() !== 'work confirmed') {
            sent.push(item)
            continue
          }
          confirmed.push({
            id: item.id,
            code: item.quotation_number?.trim() || `ENQ-${item.sl_no ?? item.id}`,
            title: item.project_name?.trim() || '—',
            clientName: item.client_name?.trim() || '—',
            subtitle: item.remarks?.trim() || undefined,
            budget: item.quotation_amount == null ? undefined : `₹${Number(item.quotation_amount).toLocaleString('en-IN')}`,
            status: 'converted',
            sourceStatus: item.source_status,
            schedulerLink: schedulerEnquiryUrl(item.id),
          })
        }
        setConfirmedEnquiries(confirmed)
        setCustomerEnquiries(sent)
        setCustomerLoadState('ready')
      })
      .catch(() => {
        if (!controller.signal.aborted) setCustomerLoadState('error')
      })
    return () => controller.abort()
  }, [departmentId, quotationTab, showSentToCustomer, dateFrom, dateTo, refreshTrigger])

  useEffect(() => {
    if (!showSentToProduction) return
    let active = true
    setLoadingProductionEnquiries(true)
    setProductionEnquiryError(false)
    setProductionEnquiries([])

    productionApi.listConfirmedWork()
      .then((items) => {
        if (active) {
          setProductionEnquiries(items.filter((item) =>
            item.enquiry_id && ['production', 'under production'].includes(item.production_status?.trim().toLowerCase() || ''),
          ))
        }
      })
      .catch(() => {
        if (active) setProductionEnquiryError(true)
      })
      .finally(() => {
        if (active) setLoadingProductionEnquiries(false)
      })

    return () => { active = false }
  }, [showSentToProduction, refreshTrigger])

  const sentRows = useMemo(() => {
    if (showSentToCustomer) {
      return customerEnquiries.map((item) => ({
        id: item.id,
        reference: item.quotation_number?.trim() || `ENQ-${item.sl_no ?? item.id}`,
        customerProject: [item.client_name?.trim(), item.project_name?.trim()].filter(Boolean).join(' / ') || '—',
        amount: item.quotation_amount,
        status: item.source_status?.trim() || 'Sent to Costumer',
      }))
    }
    if (!showSentToProduction) return []
    const enquiryQuoteNumbers = new Set(
      productionEnquiries.map((item) => item.confirmed_quotation_no?.trim().toLowerCase()).filter(Boolean),
    )
    const quotationsByNumber = new Map(rawQuotations.map((q) => [q.quotation_number.trim().toLowerCase(), q]))
    return [
      ...productionEnquiries.map((item) => {
        const quotationNumber = item.confirmed_quotation_no?.trim()
        const quote = quotationNumber ? quotationsByNumber.get(quotationNumber.toLowerCase()) : undefined
        return {
          id: `scheduler-${item.id}`,
          reference: quotationNumber || `ENQ-${item.enquiry_number ?? item.enquiry_id}`,
          customerProject: [item.client_name?.trim(), item.project_name?.trim()].filter(Boolean).join(' / ')
            || quote?.customer_company || quote?.customer_name || '—',
          amount: quote?.approved_value ?? item.quotation_amount ?? quote?.total_amount,
          status: item.production_status?.trim() || 'Production',
        }
      }),
      ...rawQuotations
        .filter((q) => (q.status === 'Converted' || q.has_work_order)
          && !enquiryQuoteNumbers.has(q.quotation_number.trim().toLowerCase()))
        .map((q) => ({
          id: q.id,
          reference: q.quotation_number,
          customerProject: q.customer_company || q.customer_name || 'Client',
          amount: q.approved_value ?? q.total_amount,
          status: 'converted',
        })),
    ]
  }, [showSentToCustomer, customerEnquiries, showSentToProduction, productionEnquiries, rawQuotations])

  // Load summary KPIs (SWR cached per department & range)
  useEffect(() => {
    const isManualRefresh = refreshTrigger > 0
    if (isManualRefresh) {
      invalidateCache(`dept-summary:${departmentId}:`)
    } else {
      const cached = getCachedData<any>(summaryCacheKey)
      if (cached) setLiveSummary(cached)
    }

    const params = new URLSearchParams()
    if (dateFrom) params.set('date_from', dateFrom)
    if (dateTo) params.set('date_to', dateTo)
    const url = `/api/dashboard/${departmentId}/summary${params.size ? `?${params.toString()}` : ''}`
    apiFetch<any>(url)
      .then((data) => {
        if (data) {
          setCachedData(summaryCacheKey, data)
          setLiveSummary(data)
        }
      })
      .catch((err) => {
        console.warn(`Could not load live summary for ${departmentId}:`, err)
      })
  }, [departmentId, summaryCacheKey, dateFrom, dateTo, refreshTrigger])

  // Load actual department data with instant SWR hydration + fast compact backend fetch
  useEffect(() => {
    if (showConverted) return
    let isMounted = true
    const controller = new AbortController()
    const isManualRefresh = refreshTrigger !== handledRefreshRef.current
    handledRefreshRef.current = refreshTrigger

    if (isManualRefresh) {
      invalidateCache(`dept-records:${departmentId}:`)
    }

    const cached = !isManualRefresh ? getCachedData<CachedDepartmentRecords>(recordsCacheKey) : null
    if (cached) {
      setRecords(cached.records)
      setServerTotal(cached.total)
      if (cached.rawQuotations) setRawQuotations(cached.rawQuotations)
      if (cached.rawFeedback) setRawFeedback(cached.rawFeedback)
      if (cached.feedbackFiles) setFeedbackFiles(cached.feedbackFiles)
      if (cached.rawProduction) setRawProduction(cached.rawProduction)
      setLoadingRecords(false)
    } else {
      setLoadingRecords(true)
    }
    setLoadError(null)

    const fetchRecords = async (): Promise<CachedDepartmentRecords> => {
      const registerQuery = {
        page, page_size: pageSize, date_from: dateFrom, date_to: dateTo, compact: true,
        search: searchTerm || undefined,
        dashboard_filter: showDroppedDesigns ? 'dropped' : (selectedFilter === 'all' ? undefined : selectedFilter),
        signal: controller.signal,
      }
      if (departmentId === 'enquiries') {
        const res = await enquiryApi.list(registerQuery)
        const mapped = (res.items || []).map((e) => {
          let uiStatus = 'pending'
          const s = (e.status || '').toLowerCase()
          if (s.includes('qualif')) uiStatus = 'qualified'
          else if (s.includes('convert')) uiStatus = 'converted'
          else if (e.source_status?.trim().toLowerCase() === 'dropped') uiStatus = 'dropped'
          else if (s.includes('reject') || s.includes('cancel')) uiStatus = 'rejected'

          return {
            id: e.id,
            code: e.enquiry_number,
            title: e.customer_company || e.customer_name || 'Direct Customer',
            subtitle: e.requirement_summary || e.customer_name || 'Commercial Enquiry',
            dropReason: uiStatus === 'dropped' ? e.drop_reason || undefined : undefined,
            status: uiStatus,
            date: (e.created_at || '').slice(0, 10),
            budget: e.estimated_budget
              ? `₹${Number(e.estimated_budget).toLocaleString('en-IN')}`
              : undefined,
            assignedTo: e.assigned_employee_name || 'Unassigned',
            qualifiedBy: e.qualified_by_name || undefined,
            link: `/enquiries/${e.id}`,
          }
        })
        return { records: mapped, total: res.total }
      } else if (departmentId === 'designs') {
        const res = await designApi.listDesigns(registerQuery)
        const mapped = (res.items || []).map((d) => {
          const st = (d.status || '').toLowerCase().replaceAll('_', ' ')
          let status = 'pending'
          if (st.includes('drop')) status = 'dropped'
          else if (st.includes('complet') || st.includes('approve')) status = 'completed'
          else if (st === 'in progress') status = 'in_progress'

          return {
            id: d.id,
            code: d.design_number,
            title: d.title,
            subtitle: d.description?.trim() || d.remarks?.trim() || (d.enquiry_number ? `Ref: ${d.enquiry_number}` : '—'),
            status,
            dropReason: d.drop_reason?.trim() || (status === 'dropped' ? d.remarks?.trim() : undefined) || undefined,
            date: d.expected_completion_date || '',
            assignedTo: d.assigned_designer_name || 'Design Team',
            priority: d.priority || 'Medium',
            siteLocation: d.site_location || '-',
            approvalStatus: d.approval_status || 'Pending',
            link: d.source_enquiry_id ? undefined : `/designs/${d.id}`,
            schedulerLink: d.source_enquiry_id ? schedulerEnquiryUrl(d.source_enquiry_id) : undefined,
          }
        })
        return { records: mapped, total: res.total }
      } else if (departmentId === 'quotations') {
        const res = await quotationApi.listQuotations(registerQuery)
        const relatedQuotes = showSentToProduction
          ? (await quotationApi.listQuotations({ page_size: 2000, date_from: dateFrom, date_to: dateTo, compact: true, signal: controller.signal })).items
          : []
        const items = res.items || []
        const mapped = items.map((q) => {
          const st = (q.status || '').toLowerCase()
          let status = 'pending'
          if (st === 'approved') status = 'approved'
          else if (st.includes('convert')) status = 'converted'
          else if (st.includes('reject')) status = 'rejected'

          return {
            id: q.id,
            code: q.quotation_number,
            title: q.customer_company || q.customer_name || 'Client',
            clientName: q.customer_name || q.customer_company || '—',
            subtitle: q.remarks?.trim() || (q.enquiry_number ? `Ref: ${q.enquiry_number}` : 'Estimate'),
            status,
            budget: q.total_amount
              ? `₹${Number(q.total_amount).toLocaleString('en-IN')}`
              : undefined,
            date: (q.created_at || '').slice(0, 10),
            link: `/quotations/${q.id}`,
          }
        })
        return { records: mapped, total: res.total, rawQuotations: relatedQuotes }
      } else if (departmentId === 'production') {
        const res = await productionApi.listDashboardJobs(registerQuery)
        function mapLocal(wo: NonNullable<(typeof res.items)[number]["local"]>): DashboardRecord {
          const st = (wo.status || '').toLowerCase()
          let status = st.includes('cancel') ? 'cancelled' : 'active'
          if (st.includes('complet')) status = 'completed'
          else if (st.includes('delay')) status = 'delayed'

          return {
            id: wo.id,
            code: wo.work_order_number,
            title: wo.title,
            subtitle: wo.customer_company || wo.customer_name || 'Production Order',
            status,
            date: wo.planned_end_date || wo.planned_start_date || 'In Progress',
            addedAt: wo.created_at,
            assignedTo: wo.responsible_team || undefined,
            link: `/production/${wo.id}`,
          }
        }
        const mapScheduler = (record: ConfirmedProductionRecord): DashboardRecord => ({
          id: `confirmed-${record.id}`,
          code: record.job_card_no?.trim() || (record.enquiry_id ? `ENQ-${record.enquiry_number ?? record.enquiry_id}` : '—'),
          title: record.project_name?.trim() || 'Confirmed work',
          clientName: record.client_name?.trim(),
          subtitle: [
            record.confirmed_quotation_no?.trim() && `Quote: ${record.confirmed_quotation_no.trim()}`,
            record.remarks?.trim(),
          ].filter(Boolean).join(' · '),
          status: record.status_group,
          sourceStatus: record.production_status?.trim(),
          date: record.record_date || record.job_card_date || record.source_created_at?.slice(0, 10),
          addedAt: record.added_at,
          schedulerLink: record.enquiry_id ? schedulerEnquiryUrl(record.enquiry_id) : undefined,
        })
        const calendarOrders = showProductionCalendar
          ? (await productionApi.listWorkOrders({ page_size: 2000, date_from: dateFrom, date_to: dateTo, compact: true })).items
          : []
        return {
          records: res.items.flatMap((item) => item.local ? [mapLocal(item.local)] : item.scheduler ? [mapScheduler(item.scheduler)] : []),
          rawProduction: calendarOrders,
          total: res.total,
        }
      } else if (departmentId === 'feedback') {
        const res = await feedbackApi.listFeedback({ ...registerQuery, category: feedbackTab === 'all' ? undefined : feedbackTab })
        const items = res.items || []
        let filesMap: Record<string, { id: string; file_name: string }[]> = {}
        if (items.length > 0) {
          try {
            filesMap = await filesApi.batch(
              'feedback',
              items.map((f) => f.id),
            )
          } catch {
            filesMap = {}
          }
        }
        const mapped = items.map((f) => ({
          id: f.id,
          code: `FB-${f.id.slice(0, 4).toUpperCase()}`,
          title: f.customer_company || f.customer_name || 'Client',
          subtitle: f.comments || 'Feedback entry',
          status: (f.status || '').toLowerCase().includes('await') ? 'awaiting' : 'received',
          date: (f.received_at || f.created_at || '').slice(0, 10),
          link: `/feedback/${f.id}`,
        }))
        return { records: mapped, rawFeedback: items, feedbackFiles: filesMap, total: res.total }
      }
      return { records: [] }
    }

    fetchRecords()
      .then((payload) => {
        if (!isMounted) return
        setCachedData(recordsCacheKey, payload)
        setRecords(payload.records)
        setServerTotal(payload.total)
        if (payload.rawQuotations !== undefined) setRawQuotations(payload.rawQuotations)
        if (payload.rawFeedback !== undefined) setRawFeedback(payload.rawFeedback)
        if (payload.feedbackFiles !== undefined) setFeedbackFiles(payload.feedbackFiles)
        if (payload.rawProduction !== undefined) setRawProduction(payload.rawProduction)
      })
      .catch((err: any) => {
        if (controller.signal.aborted) return
        console.warn(`Could not load records for ${departmentId}:`, err)
        if (isMounted) {
          setLoadError(err?.message || 'Failed to load records from database')
        }
      })
      .finally(() => {
        if (isMounted) setLoadingRecords(false)
      })

    return () => {
      isMounted = false
      controller.abort()
    }
  }, [focusedDesign, departmentId, recordsCacheKey, dateFrom, dateTo, refreshTrigger, showSentToProduction, showProductionCalendar, showDroppedDesigns, showConverted])

  // Build KPI Options
  const kpis: {
    label: string
    value: string
    note: string
    filterKey: string
    alert?: boolean
  }[] = useMemo(() => {
    if (liveSummary) {
      return [
        {
          label: liveSummary.primary_label,
          value: liveSummary.primary_value,
          note: liveSummary.trend || 'From live database',
          filterKey: 'all',
        },
        ...liveSummary.metrics.map((m) => {
          const filterKey = normalizeFilterKey(m.label)
          if (departmentId === 'quotations' && filterKey === 'converted') {
            return {
              label: m.label,
              value: customerLoadState === 'ready' ? String(confirmedEnquiries.length) : '—',
              note: customerLoadState === 'error' ? 'Scheduler unavailable' : 'Work Confirmed enquiries',
              filterKey,
            }
          }
          return {
            label: m.label,
            value: m.value,
            note: filterKey === 'dropped' ? 'Dropped from design' : 'Current status count',
            filterKey,
            alert: filterKey === 'dropped',
          }
        }),
      ]
    }

    // Fallback if summary not loaded yet
    const totalCount = records.length
    if (departmentId === 'enquiries') {
      const qCount = records.filter((r) => r.status === 'qualified').length
      const pCount = records.filter((r) => r.status === 'pending').length
      const cCount = records.filter((r) => r.status === 'converted').length
      return [
        { label: 'Total enquiries', value: String(totalCount), note: 'All registered', filterKey: 'all' },
        { label: 'Qualified', value: String(qCount), note: 'Current status count', filterKey: 'qualified' },
        { label: 'Pending', value: String(pCount), note: 'Current status count', filterKey: 'pending' },
        { label: 'Converted', value: String(cCount), note: 'Current status count', filterKey: 'converted' },
      ]
    }

    return [
      { label: `Total ${meta.label}`, value: String(totalCount), note: 'All records', filterKey: 'all' },
    ]
  }, [liveSummary, records, departmentId, meta.label, confirmedEnquiries, customerLoadState])

  // Attention Items
  const attentionItems = useMemo(() => {
    const pendingItems = records.filter((r) => r.status === 'pending')
    if (pendingItems.length > 0) {
      return pendingItems.slice(0, 4).map((r) => ({
        code: r.code,
        title: r.title,
        subtitle: r.subtitle || 'Pending review & qualification',
        link: r.link,
      }))
    }
    return []
  }, [records])

  // Filtered & Searched records
  const filteredRecords = useMemo(() => {
    if (pagedRegister && !showConverted) return records
    return (showConverted ? confirmedEnquiries : records).filter((rec) => {
      // 1. Status Filter
      if (selectedFilter !== 'all') {
        const recStatus = (rec.status || '').toLowerCase().replace(/\s+/g, '_')
        const target = selectedFilter.toLowerCase()
        if (recStatus !== target && !recStatus.includes(target)) {
          return false
        }
      }

      // 2. Search Query
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase()
        const matchCode = rec.code.toLowerCase().includes(q)
        const matchTitle = rec.title.toLowerCase().includes(q)
        const matchClientName = (rec.clientName || '').toLowerCase().includes(q)
        const matchSubtitle = (rec.subtitle || '').toLowerCase().includes(q)
        const matchStatus = rec.status.toLowerCase().includes(q) || (rec.sourceStatus || '').toLowerCase().includes(q)
        if (!matchCode && !matchTitle && !matchClientName && !matchSubtitle && !matchStatus) {
          return false
        }
      }

      return true
    })
  }, [records, selectedFilter, searchQuery, pagedRegister, showConverted, confirmedEnquiries])

  // Pagination
  const matchingCount = pagedRegister && !showConverted ? serverTotal ?? 0 : filteredRecords.length
  const totalPages = Math.ceil(matchingCount / pageSize) || 1
  useEffect(() => { if (!loadingRecords) setPage((current) => Math.min(current, totalPages)) }, [loadingRecords, totalPages])
  const paginatedRecords = useMemo(() => {
    if (pagedRegister && !showConverted) return filteredRecords
    const start = (page - 1) * pageSize
    return filteredRecords.slice(start, start + pageSize)
  }, [filteredRecords, page, pageSize, pagedRegister, showConverted])

  const recordsPager = (
    totalPages > 1 && (
      <div className="flex items-center justify-between border-t border-border pt-3 mt-3 text-xs text-muted-foreground">
        <span>
          Showing {(page - 1) * pageSize + 1}–
          {Math.min(page * pageSize, matchingCount)} of {matchingCount}
        </span>
        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            size="sm"
            disabled={loadingRecords || page === 1}
            onClick={() => setPage((p) => Math.max(p - 1, 1))}
            className="h-7 px-2 text-xs"
          >
            <ChevronLeft className="size-3.5" />
            <span className="hidden sm:inline ml-1">Prev</span>
          </Button>
          <span className="px-2 font-medium text-foreground">
            {page} / {totalPages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={loadingRecords || page >= totalPages}
            onClick={() => setPage((p) => Math.min(p + 1, totalPages))}
            className="h-7 px-2 text-xs"
          >
            <span className="hidden sm:inline mr-1">Next</span>
            <ChevronRight className="size-3.5" />
          </Button>
        </div>
      </div>
    )
  )

  const activeKpi = kpis.find((k) => k.filterKey === selectedFilter)

  return (
    <PageContainer>
      {/* Back Button */}
      <Link
        to="/"
        className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowLeft className="size-3.5" />
        <span>Back to Overview</span>
      </Link>

      {/* Header */}
      <PageHeader
        title={`${meta.label} Management`}
        description={`Operational control, dispatch queues, and metrics for ${meta.label.toLowerCase()}.`}
        icon={
          <span className={`grid size-10 place-items-center rounded-lg ${meta.chip}`}>
            <Icon className="size-5" />
          </span>
        }
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setRefreshTrigger((prev) => prev + 1)}
              disabled={refreshingRecords}
              title="Refresh database records"
            >
              <RefreshCw className={cn('size-3.5', refreshingRecords && 'animate-spin')} />
              <span>Refresh</span>
            </Button>
          </div>
        }
      />

      {departmentId === 'designs' && (() => {
        const droppedCount = liveSummary?.metrics.find((m) => m.label.toLowerCase() === 'dropped')?.value
        return (
          <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
            <button
              type="button"
              onClick={() => {
                setPage(1)
                setSearchParams({})
              }}
              className={cn(
                'px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer',
                designTab === 'overview'
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'bg-card border border-border text-muted-foreground hover:text-foreground hover:bg-muted/40',
              )}
            >
              Designs Management
            </button>
            <button
              type="button"
              onClick={() => {
                setPage(1)
                setSearchParams({ tab: 'dropped' })
              }}
              className={cn(
                'inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer',
                designTab === 'dropped'
                  ? 'bg-danger text-white shadow-xs'
                  : 'bg-danger-soft/70 border border-danger/40 text-danger hover:bg-danger-soft',
              )}
            >
              <Ban className="size-3.5" />
              <span>Dropped</span>
              {droppedCount !== undefined && (
                <span
                  className={cn(
                    'rounded-full px-1.5 py-0.2 text-[10px] tabular-nums font-bold',
                    designTab === 'dropped' ? 'bg-white/20 text-white' : 'bg-danger/15 text-danger',
                  )}
                >
                  {droppedCount}
                </span>
              )}
            </button>
          </div>
        )
      })()}

      {departmentId === 'quotations' && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
          {[
            { id: 'overview', label: 'Quotations Management' },
            { id: 'follow_up', label: 'Follow Up' },
            { id: 'sent_to_production', label: 'Sent to Production' },
            { id: 'sent_to_customer', label: 'Sent to Costumer' },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setQuotationTab(tab.id as any)}
              className={cn(
                'px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer',
                quotationTab === tab.id
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'bg-card border border-border text-muted-foreground hover:text-foreground hover:bg-muted/40',
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {departmentId === 'production' && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
          {[
            { id: 'overview', label: 'Production Management' },
            { id: 'calendar', label: 'Production Calendar' },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setSearchParams(tab.id === 'calendar' ? { tab: 'calendar' } : {})}
              className={cn(
                'px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer',
                productionTab === tab.id
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'bg-card border border-border text-muted-foreground hover:text-foreground hover:bg-muted/40',
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {departmentId === 'feedback' && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
          {[
            { id: 'all', label: 'All Feedback' },
            { id: 'Interior', label: 'Interior' },
            { id: 'Exterior', label: 'Exterior' },
            { id: 'Signage', label: 'Signage' },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => { setPage(1); setFeedbackTab(tab.id as typeof feedbackTab) }}
              className={cn(
                'px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer',
                feedbackTab === tab.id
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'bg-card border border-border text-muted-foreground hover:text-foreground hover:bg-muted/40',
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {showDroppedDesigns ? (
        <Card className="p-5 space-y-4 border-danger/40 bg-gradient-to-br from-danger-soft/25 via-card to-card">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-danger/20 pb-3">
            <div className="flex items-start gap-3">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-danger/15 text-danger border border-danger/30">
                <Ban className="size-4" />
              </span>
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-sm font-semibold text-danger">Dropped Designs</h3>
                  <span className="rounded-full bg-danger/15 px-2 py-0.5 text-xs font-bold text-danger tabular-nums">
                    {matchingCount}
                  </span>
                </div>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Designs dropped from the workflow along with project details and why they were dropped.
                </p>
              </div>
            </div>

            <div className="relative w-52 sm:w-64">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-danger/70 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value)
                  setPage(1)
                }}
                placeholder="Search dropped designs or reason..."
                className="w-full h-8 pl-8 pr-3 text-xs rounded-md bg-background border border-danger/30 focus:outline-none focus:ring-1 focus:ring-danger text-foreground placeholder:text-muted-foreground"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[1060px] table-fixed text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-danger/25 bg-danger-soft/40 text-danger">
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-28">Identifier</th>
                  <th className="py-2.5 px-3 font-semibold w-[22%]">Design / Project</th>
                  <th className="py-2.5 px-3 font-semibold w-[28%]">Why Dropped</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-[14%]">Site / Location</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-20">Priority</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-28">Target Date</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-28">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-danger/15">
                {loadingRecords ? (
                  <tr>
                    <td colSpan={7} className="py-8 text-center text-xs text-muted-foreground">
                      <div className="flex items-center justify-center gap-2">
                        <RefreshCw className="size-4 animate-spin text-danger" />
                        <span>Loading dropped designs...</span>
                      </div>
                    </td>
                  </tr>
                ) : loadError ? (
                  <tr>
                    <td colSpan={7} className="py-8 text-center text-xs text-danger">
                      Could not fetch dropped designs: {loadError}
                    </td>
                  </tr>
                ) : paginatedRecords.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-8 text-center text-xs text-muted-foreground">
                      No dropped designs found{searchQuery ? ` matching "${searchQuery}"` : ''}.
                    </td>
                  </tr>
                ) : (
                  paginatedRecords.map((rec) => (
                    <tr key={rec.id} className="hover:bg-danger-soft/30 transition-colors">
                      <td className="py-2.5 px-3 font-mono font-bold whitespace-nowrap">
                        {rec.link ? (
                          <Link to={rec.link} className="text-danger hover:underline">{rec.code}</Link>
                        ) : rec.schedulerLink ? (
                          <a href={rec.schedulerLink} target="_blank" rel="noopener noreferrer" className="text-danger hover:underline" aria-label={`Open ${rec.code} in Designer Scheduler`}>
                            {rec.code} <ArrowUpRight className="inline size-3" aria-hidden="true" />
                          </a>
                        ) : (
                          <span className="text-danger">{rec.code}</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <p className="font-semibold text-foreground">{rec.title}</p>
                        {rec.assignedTo && (
                          <p className="text-[11px] text-muted-foreground">{rec.assignedTo}</p>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="rounded-md border border-danger/25 bg-danger-soft/50 px-2.5 py-1.5 text-xs font-medium text-danger break-words">
                          {rec.dropReason || rec.subtitle || 'No drop reason recorded'}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-muted-foreground">{rec.siteLocation || '—'}</td>
                      <td className="py-2.5 px-3 whitespace-nowrap">{rec.priority || '—'}</td>
                      <td className="py-2.5 px-3 font-mono text-muted-foreground whitespace-nowrap">{rec.date || '—'}</td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <StatusBadge department="designs" status="dropped" showIcon />
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          {recordsPager}
        </Card>
      ) : showProductionCalendar ? (
        <Card className="p-5 space-y-4">
          {(() => {
            const year = calendarMonth.getFullYear()
            const month = calendarMonth.getMonth()
            const firstDay = new Date(year, month, 1)
            const startOffset = (firstDay.getDay() + 6) % 7 // Monday = 0
            const daysInMonth = new Date(year, month + 1, 0).getDate()
            const totalCells = Math.ceil((startOffset + daysInMonth) / 7) * 7
            const monthLabel = calendarMonth.toLocaleString('en-US', { month: 'long', year: 'numeric' })
            const todayIso = toISO(new Date())
            const scheduledJobIds = new Set(calendarSlots.map((slot) => slot.schedulerJobId))
            const activeJobs = calendarJobs.filter((job) => job.status_group === 'active')
            const unscheduledCount = activeJobs.filter((job) => !scheduledJobIds.has(job.id)).length
            const visibleJobs = showScheduledJobs ? activeJobs : activeJobs.filter((job) => !scheduledJobIds.has(job.id))

            return (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-semibold text-foreground">Production Calendar</h3>
                    <p className="text-xs text-muted-foreground">
                      Job cards show when work was confirmed. Select a day to schedule production.
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 px-2 text-xs"
                      onClick={() => { setScheduleDate(''); setCalendarMonth(new Date(year, month - 1, 1)) }}
                    >
                      <ChevronLeft className="size-3.5" />
                    </Button>
                    <span className="px-2 text-xs font-semibold min-w-[120px] text-center">{monthLabel}</span>
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 px-2 text-xs"
                      onClick={() => { setScheduleDate(''); setCalendarMonth(new Date(year, month + 1, 1)) }}
                    >
                      <ChevronRight className="size-3.5" />
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 px-2.5 text-xs ml-1"
                      onClick={() => { setScheduleDate(''); setCalendarMonth(new Date()) }}
                    >
                      Today
                    </Button>
                  </div>
                </div>

                <div className="grid grid-cols-7 border border-border rounded-lg overflow-hidden text-xs">
                  {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((day) => (
                    <div key={day} className="bg-muted/40 border-b border-border px-2 py-2 font-semibold text-muted-foreground text-center">
                      {day}
                    </div>
                  ))}
                  {Array.from({ length: totalCells }).map((_, idx) => {
                    const dayNum = idx - startOffset + 1
                    const isCurrentMonth = dayNum >= 1 && dayNum <= daysInMonth
                    const cellDate = isCurrentMonth
                      ? `${year}-${String(month + 1).padStart(2, '0')}-${String(dayNum).padStart(2, '0')}`
                      : ''
                    const daySlots = isCurrentMonth
                      ? calendarSlots.filter((slot) => cellDate >= slot.startDate && cellDate <= slot.endDate)
                      : []
                    const dayJobs = isCurrentMonth ? calendarJobs.filter((job) => job.job_card_date === cellDate) : []
                    const dayOrders = isCurrentMonth
                      ? rawProduction.filter((wo) => {
                          if (daySlots.some((slot) => slot.workOrderId === wo.id)) return false
                          const start = wo.planned_start_date || wo.actual_start_date
                          const end = wo.planned_end_date || start
                          if (!start) return false
                          return cellDate >= start && cellDate <= (end || start)
                        })
                      : []

                    return (
                      <div
                        key={idx}
                        className={cn(
                          'min-h-[96px] border-b border-r border-border p-1.5 flex flex-col gap-1',
                          !isCurrentMonth && 'bg-muted/20 text-muted-foreground/40',
                          cellDate === todayIso && 'bg-primary/5',
                        )}
                      >
                        {isCurrentMonth && (
                          <button
                            type="button"
                            aria-label={`Choose ${cellDate} for scheduling`}
                            aria-pressed={scheduleDate === cellDate}
                            className={cn('self-start rounded px-1 font-mono text-[11px] hover:bg-muted', cellDate === todayIso && 'font-bold text-primary', scheduleDate === cellDate && 'bg-primary text-primary-foreground')}
                            onClick={() => {
                              setScheduleDate(cellDate)
                              document.getElementById('production-job-queue')?.focus()
                            }}
                          >
                            {dayNum}
                          </button>
                        )}
                        <div className="flex flex-col gap-1 overflow-y-auto">
                          {dayJobs.map((job) => (
                            <span key={job.id} className="rounded bg-blue-500/10 px-1.5 py-0.5 text-[10px] text-blue-400 break-words">
                              Job card · {job.project_name?.trim() || job.job_card_no || job.client_name}
                            </span>
                          ))}
                          {daySlots.map((slot) => (
                            <button
                              key={slot.id}
                              type="button"
                              onClick={() => setEditingCalendarSlot(slot)}
                              title={`${slot.title} · ${slot.stage} · ${slot.leadWorker}`}
                              className="truncate rounded border border-primary/30 bg-primary/15 px-1.5 py-0.5 text-left text-[10px] font-medium text-primary hover:bg-primary/25"
                            >
                              {slot.title} · {slot.stage}
                            </button>
                          ))}
                          {dayOrders.map((wo) => (
                            <Link
                              key={wo.id}
                              to={`/production/${wo.id}`}
                              title={`${wo.work_order_number}: ${wo.title} (${wo.status})`}
                              className={cn(
                                'px-1.5 py-0.5 rounded text-[10px] font-medium truncate border',
                                (wo.status || '').toLowerCase().includes('complet')
                                  ? 'bg-emerald-500/15 text-emerald-500 border-emerald-500/30'
                                  : (wo.status || '').toLowerCase().includes('delay')
                                    ? 'bg-rose-500/15 text-rose-500 border-rose-500/30'
                                    : 'bg-primary/15 text-primary border-primary/30',
                              )}
                            >
                              {wo.work_order_number} · {wo.title}
                            </Link>
                          ))}
                        </div>
                      </div>
                    )
                  })}
                </div>
                <div id="production-job-queue" tabIndex={-1} className="space-y-3 border-t border-border pt-4">
                  {scheduleDate && <p className="text-xs">Choose a job to schedule on {scheduleDate}. <button type="button" className="text-primary underline" onClick={() => setScheduleDate('')}>Clear date</button></p>}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold">Unscheduled jobs{calendarLoading || calendarError ? '' : ` (${unscheduledCount})`}</h3>
                    <label className="flex items-center gap-2 text-xs text-muted-foreground">
                      <input type="checkbox" checked={showScheduledJobs} onChange={(e) => setShowScheduledJobs(e.target.checked)} />
                      Include scheduled jobs
                    </label>
                  </div>
                  {calendarLoading ? <p role="status" className="text-xs text-muted-foreground">Loading jobs and slots…</p>
                    : calendarError ? <p role="alert" className="text-xs text-danger">Could not load production jobs and slots. Use Refresh to try again.</p>
                      : visibleJobs.length === 0 ? <p className="text-xs text-muted-foreground">No {showScheduledJobs ? 'active' : 'unscheduled'} jobs.</p>
                        : <ul className="divide-y divide-border">
                          {visibleJobs.map((job) => (
                            <li key={job.id} className="flex items-center justify-between gap-3 py-2">
                              <div>
                                <p className="text-sm font-medium">{job.project_name?.trim() || 'Confirmed job'}</p>
                                <p className="text-xs text-muted-foreground">
                                  {[job.client_name, job.job_card_no, job.confirmed_quotation_no && `Quote ${job.confirmed_quotation_no}`].filter(Boolean).join(' · ')}
                                </p>
                                {job.enquiry_id && (
                                  <a className="text-xs text-primary hover:underline" href={schedulerEnquiryUrl(job.enquiry_id)} target="_blank" rel="noopener noreferrer">
                                    Open Scheduler enquiry
                                  </a>
                                )}
                              </div>
                              <Button variant="outline" size="sm" onClick={() => setSelectedCalendarJob(job)}>
                                {scheduledJobIds.has(job.id) ? 'Add slot' : 'Schedule'}
                              </Button>
                            </li>
                          ))}
                        </ul>}
                </div>
                <AllocateSlotModal
                  open={!!selectedCalendarJob || !!editingCalendarSlot}
                  schedulerJob={selectedCalendarJob}
                  preselectedDate={scheduleDate || undefined}
                  existingSlot={editingCalendarSlot}
                  onClose={() => { setSelectedCalendarJob(undefined); setEditingCalendarSlot(null) }}
                  onSaveSuccess={(slot) => {
                    setScheduleDate('')
                    const [slotYear, slotMonth] = slot.startDate.split('-').map(Number)
                    setCalendarMonth(new Date(slotYear, slotMonth - 1, 1))
                    setCalendarSlots((previous) => [...previous.filter((item) => item.id !== slot.id), slot])
                    setRefreshTrigger((previous) => previous + 1)
                  }}
                />
              </>
            )
          })()}
        </Card>
      ) : departmentId === 'feedback' ? (
        <Card className="p-5 space-y-4">
          <div>
            <h3 className="text-sm font-semibold text-foreground">
              {feedbackTab === 'all'
                ? 'All Feedback'
                : `${feedbackTab} Feedback`}
            </h3>
            <p className="text-xs text-muted-foreground">
              Customer ratings, written responses, and video feedback.
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2.5 pr-3 font-semibold whitespace-nowrap">Customer / Company</th>
                  {feedbackTab === 'all' && (
                    <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Category</th>
                  )}
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Rating</th>
                  <th className="py-2.5 px-3 font-semibold">Service &amp; Product Quality</th>
                  <th className="py-2.5 px-3 font-semibold">Suggestions / Complaints</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Attachments</th>
                  <th className="py-2.5 pl-3 font-semibold whitespace-nowrap">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {(() => {
                  const filtered =
                    feedbackTab === 'all'
                      ? rawFeedback
                      : rawFeedback.filter(
                          (f) => (f.category || '').trim().toLowerCase() === feedbackTab.toLowerCase(),
                        )
                  if (loadingRecords || loadError || filtered.length === 0) {
                    return (
                      <tr>
                        <td colSpan={feedbackTab === 'all' ? 7 : 6} className="py-8 text-center text-muted-foreground">
                          {loadingRecords
                            ? 'Loading feedback…'
                            : loadError
                              ? 'Could not load feedback. Use Refresh to try again.'
                              : `No ${feedbackTab === 'all' ? '' : `${feedbackTab} `}feedback records found.`}
                        </td>
                      </tr>
                    )
                  }
                  return filtered.map((f) => {
                    const imgs = feedbackFiles[f.id] || []
                    return (
                      <tr key={f.id} className="hover:bg-muted/30">
                        <td className="py-2.5 pr-3 font-medium align-top">
                          <Link to={`/feedback/${f.id}`} className="text-primary hover:underline">
                            {f.customer_company || f.customer_name || 'Client'}
                          </Link>
                          {f.source_system === 'video_feedback' && <p className="text-muted-foreground">Video feedback</p>}
                          {f.source_system === 'google_forms' && <p className="text-muted-foreground">Google Form</p>}
                        </td>
                        {feedbackTab === 'all' && (
                          <td className="py-2.5 px-3 whitespace-nowrap align-top">
                            <span className="rounded bg-muted px-2 py-0.5 text-[11px] font-medium text-foreground">
                              {f.category || '—'}
                            </span>
                          </td>
                        )}
                        <td className="py-2.5 px-3 font-mono whitespace-nowrap align-top">
                          {f.rating != null ? `${f.rating} / 5` : '—'}
                        </td>
                        <td className="py-2.5 px-3 text-muted-foreground align-top">{f.comments || '—'}</td>
                        <td className="py-2.5 px-3 text-muted-foreground align-top">
                          {[f.suggestions, f.complaints].filter(Boolean).join(' • ') || '—'}
                        </td>
                        <td className="py-2.5 px-3 whitespace-nowrap align-top">
                          {imgs.length > 0 ? (
                            <div className="flex flex-wrap gap-1.5">
                              {imgs.map((img) => (
                                <Link
                                  key={img.id}
                                  to={`/feedback/${f.id}`}
                                  className="text-primary underline"
                                >
                                  {img.file_name}
                                </Link>
                              ))}
                            </div>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td className="py-2.5 pl-3 whitespace-nowrap align-top">
                          <StatusBadge
                            department="feedback"
                            status={(f.status || '').toLowerCase().includes('await') ? 'awaiting' : 'received'}
                          />
                        </td>
                      </tr>
                    )
                  })
                })()}
              </tbody>
            </table>
          </div>
          {recordsPager}
        </Card>
      ) : departmentId === 'quotations' && quotationTab === 'follow_up' ? (
        attentionDates.length === 0 && (
          <Card className="p-5 text-xs text-muted-foreground">
            {attentionMessage || 'No quotation follow-ups available.'}
          </Card>
        )
      ) : showSentToProduction || showSentToCustomer ? (
        <Card className="p-5 space-y-4">
          {showSentToCustomer ? (
            <h3 className="text-sm font-semibold text-foreground">Sent to Costumer</h3>
          ) : <div>
            <h3 className="text-sm font-semibold text-foreground">Sent to Production</h3>
            <p className="text-xs text-muted-foreground">
              Enquiries in production and quotations transferred to Production.
            </p>
          </div>}
          {showSentToProduction && productionEnquiryError && (
            <p role="alert" className="text-xs text-destructive">Could not load Scheduler production enquiries. Use Refresh to retry.</p>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2.5 pr-3 font-semibold whitespace-nowrap">Quotation / Enquiry</th>
                  <th className="py-2.5 px-3 font-semibold">Customer / Project</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Quotation Value</th>
                  <th className="py-2.5 px-3 font-semibold whitespace-nowrap">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {sentRows.map((row) => (
                  <tr key={row.id} className="hover:bg-muted/30">
                    <td className="py-2.5 pr-3 font-mono font-semibold text-primary whitespace-nowrap">
                      {showSentToCustomer ? (
                        <a href={schedulerEnquiryUrl(row.id)} target="_blank" rel="noreferrer" className="hover:underline">
                          {row.reference} <ArrowUpRight className="inline size-3" />
                        </a>
                      ) : row.reference}
                    </td>
                    <td className="py-2.5 px-3">{row.customerProject}</td>
                    <td className="py-2.5 px-3 font-mono whitespace-nowrap">
                      {row.amount == null || row.amount === '' ? '—' : `₹${Number(row.amount).toLocaleString('en-IN')}`}
                    </td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <StatusBadge department="quotations" status={row.status} />
                    </td>
                  </tr>
                ))}
                {!sentRows.length && (
                  <tr>
                    <td colSpan={4} className="py-4 text-center text-muted-foreground">
                      {showSentToCustomer ? (
                        customerLoadState === 'loading' ? 'Loading enquiries…'
                          : customerLoadState === 'error' ? 'Could not load Scheduler enquiries. Use Refresh to retry.'
                          : 'No enquiries sent to customers in this date range.'
                      ) : refreshingRecords ? 'Loading production records…'
                        : loadError || productionEnquiryError ? 'Production records could not be fully loaded.'
                        : 'No records sent to production.'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      ) : (
        <>
          {/* Interactive Option Cards */}
      <div className={cn('grid gap-4 sm:grid-cols-2', kpis.length === 5 ? 'lg:grid-cols-5' : 'lg:grid-cols-4')}>
        {kpis.map((kpi) => {
          const isSelected = selectedFilter === kpi.filterKey
          return (
            <button
              type="button"
              key={kpi.label}
              onClick={() => {
                setSelectedFilter(kpi.filterKey)
                setPage(1)
              }}
              className={cn(
                'group relative flex flex-col items-start p-5 rounded-xl border text-left transition-all duration-200 cursor-pointer select-none',
                kpi.alert
                  ? isSelected
                    ? 'bg-danger-soft/60 border-danger ring-2 ring-danger/40 shadow-lg shadow-danger/10'
                    : 'bg-danger-soft/25 border-danger/40 hover:border-danger hover:bg-danger-soft/40'
                  : isSelected
                    ? 'bg-card border-primary ring-2 ring-primary/40 shadow-lg shadow-primary/5'
                    : 'bg-card border-border hover:border-primary/50 hover:bg-muted/20'
              )}
            >
              <div className="flex w-full items-center justify-between">
                <p
                  className={cn(
                    'text-xs font-semibold transition-colors',
                    kpi.alert
                      ? 'text-danger'
                      : isSelected
                        ? 'text-primary'
                        : 'text-muted-foreground group-hover:text-foreground'
                  )}
                >
                  {kpi.label}
                </p>
                {isSelected ? (
                  <span
                    className={cn(
                      'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold',
                      kpi.alert ? 'bg-danger/15 text-danger' : 'bg-primary/10 text-primary',
                    )}
                  >
                    <Check className="size-3" />
                    Selected
                  </span>
                ) : (
                  <span className={cn('text-[10px] opacity-0 group-hover:opacity-100 transition-opacity', kpi.alert ? 'text-danger' : 'text-muted-foreground')}>
                    Click to filter
                  </span>
                )}
              </div>

              <p
                className={cn(
                  'mt-2 font-display text-3xl font-extrabold tracking-tight tabular-nums',
                  kpi.alert ? 'text-danger' : 'text-foreground'
                )}
              >
                {kpi.value}
              </p>

              <div className="mt-1 flex w-full items-center justify-between">
                <p className={cn('text-xs', kpi.alert ? 'text-danger/80' : 'text-muted-foreground')}>{kpi.note}</p>
                <span className={cn('text-[11px] font-medium', kpi.alert ? 'text-danger' : 'text-primary')}>
                  {isSelected ? 'Viewing data ↓' : 'Click to view'}
                </span>
              </div>
            </button>
          )
        })}
      </div>

      {/* Full-Width Records Table */}
      <div className="grid gap-6 lg:grid-cols-3">
        {/* Actual Records Table */}
        <Card className={cn('p-5 lg:col-span-3', selectedFilter === 'dropped' && departmentId === 'designs' && 'border-danger/40')}>
          {/* Header with Title, Count, Search & Filter State */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-3">
            <div>
              <div className="flex items-center gap-2">
                <h3 className={cn('text-sm font-semibold', selectedFilter === 'dropped' && departmentId === 'designs' ? 'text-danger' : 'text-foreground')}>
                  {selectedFilter === 'all'
                    ? `All ${meta.label}`
                    : `${activeKpi?.label || selectedFilter} ${meta.label}`}
                </h3>
                <span className={cn(
                  'rounded-full px-2 py-0.5 text-xs font-bold tabular-nums',
                  selectedFilter === 'dropped' && departmentId === 'designs' ? 'bg-danger/15 text-danger' : 'bg-primary/10 text-primary',
                )}>
                  {matchingCount}
                </span>
              </div>
              <p className="text-xs text-muted-foreground mt-0.5">
                {selectedFilter === 'all'
                  ? `Showing all records. Click any card above to filter.`
                  : `Filtered by ${activeKpi?.label || selectedFilter}. Click any card to switch.`}
              </p>
            </div>

            <div className="flex items-center gap-2">
              <div className="relative w-48 sm:w-60">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value)
                    setPage(1)
                  }}
                  placeholder={`Search ${meta.label.toLowerCase()}...`}
                  className="w-full h-8 pl-8 pr-3 text-xs rounded-md bg-muted/40 border border-border focus:outline-none focus:ring-1 focus:ring-primary text-foreground placeholder:text-muted-foreground"
                />
              </div>
              {selectedFilter !== 'all' && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setSelectedFilter('all')
                    setPage(1)
                  }}
                  className="text-xs h-8 px-2"
                >
                  Show all
                </Button>
              )}
            </div>
          </div>

          {/* Table Data */}
          <div className="overflow-x-auto mt-2">
            <table className={cn('w-full table-fixed text-left text-xs', departmentId === 'designs' && 'min-w-[1120px]')}>
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2.5 pr-3 font-semibold whitespace-nowrap w-28">Identifier</th>
                  {departmentId === 'quotations' && (
                    <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-40">Client Name</th>
                  )}
                  <th className={cn('py-2.5 px-3 font-semibold', departmentId === 'designs' && 'w-[26%]')}>Details / Entity</th>
                  <th className="py-2.5 px-3 font-semibold">
                    {departmentId === 'designs' && selectedFilter === 'dropped' ? 'Why Dropped' : 'Requirement / Notes'}
                  </th>
                  {departmentId === 'enquiries' && (
                    <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-36">Qualified By</th>
                  )}
                  {departmentId === 'quotations' && (
                    <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-36">Quotation Value</th>
                  )}
                  {departmentId === 'designs' && (
                    <>
                      <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-[14%]">Site / Location</th>
                      <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-20">Priority</th>
                      <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-24">Approval</th>
                      <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-28">Due Date</th>
                    </>
                  )}
                  {departmentId === 'production' && (
                    <th className="py-2.5 px-3 font-semibold whitespace-nowrap w-44">Added to Production (IST)</th>
                  )}
                  <th className="py-2.5 pl-3 font-semibold whitespace-nowrap w-28">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {loadingRecords ? (
                  <tr>
                    <td
                      colSpan={departmentId === 'designs' ? 8 : departmentId === 'quotations' ? 6 : departmentId === 'enquiries' || departmentId === 'production' ? 5 : 4}
                      className="py-8 text-center text-xs text-muted-foreground"
                    >
                      <div className="flex items-center justify-center gap-2">
                        <RefreshCw className="size-4 animate-spin text-primary" />
                        <span>Loading records...</span>
                      </div>
                    </td>
                  </tr>
                ) : loadError ? (
                  <tr>
                    <td
                      colSpan={departmentId === 'designs' ? 8 : departmentId === 'quotations' ? 6 : departmentId === 'enquiries' || departmentId === 'production' ? 5 : 4}
                      className="py-8 text-center text-xs"
                    >
                      <div className="flex flex-col items-center gap-2 text-danger">
                        <span>Could not fetch records: {loadError}</span>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setRefreshTrigger((prev) => prev + 1)}
                        >
                          <RefreshCw className="size-3.5 mr-1.5" />
                          Retry
                        </Button>
                      </div>
                    </td>
                  </tr>
                ) : paginatedRecords.length === 0 ? (
                  <tr>
                    <td
                      colSpan={departmentId === 'designs' ? 8 : departmentId === 'quotations' ? 6 : departmentId === 'enquiries' || departmentId === 'production' ? 5 : 4}
                      className="py-8 text-center text-xs text-muted-foreground"
                    >
                      No records found
                      {selectedFilter !== 'all' ? ` matching "${activeKpi?.label || selectedFilter}"` : ''}
                      {searchQuery ? ` and query "${searchQuery}"` : ''}.
                    </td>
                  </tr>
                ) : (
                  paginatedRecords.map((rec) => (
                    <tr key={rec.id} className={cn('hover:bg-muted/30 transition-colors', rec.status === 'dropped' && 'bg-danger-soft/20 hover:bg-danger-soft/35')}>
                      <td className="py-2.5 pr-3 font-mono font-bold whitespace-nowrap">
                        {rec.link ? (
                          <Link to={rec.link} className="text-primary hover:underline">{rec.code}</Link>
                        ) : rec.schedulerLink ? (
                          <a href={rec.schedulerLink} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline" aria-label={`Open ${rec.code} in Designer Scheduler`}>
                            {rec.code} <ArrowUpRight className="inline size-3" aria-hidden="true" />
                          </a>
                        ) : rec.code}
                      </td>
                      {departmentId === 'quotations' && (
                        <td className="py-2.5 px-3 text-foreground truncate" title={rec.clientName || '—'}>
                          {rec.clientName || '—'}
                        </td>
                      )}
                      <td className="py-2.5 px-3">
                        <p className="font-semibold text-foreground">{rec.title}</p>
                        {rec.assignedTo && (
                          <p className="text-[11px] text-muted-foreground">{rec.assignedTo}</p>
                        )}
                        {departmentId === 'production' && rec.clientName && (
                          <p className="text-[11px] text-muted-foreground">{rec.clientName}</p>
                        )}
                      </td>
                      <td className="py-2.5 px-3 text-muted-foreground max-w-xs" title={rec.dropReason || rec.subtitle}>
                        {departmentId === 'enquiries' && rec.status === 'dropped' ? (
                          <>
                            <span className="block break-words">{rec.subtitle}</span>
                            <span className="mt-1 block break-words text-danger">
                              <strong>Why dropped?</strong> {rec.dropReason || 'No reason recorded.'}
                            </span>
                          </>
                        ) : rec.status === 'dropped' ? (
                          <span className="text-danger font-medium break-words">
                            {rec.dropReason || rec.subtitle || 'No drop reason recorded'}
                          </span>
                        ) : (
                          <span className="block truncate">{rec.subtitle || '—'}</span>
                        )}
                      </td>
                      {departmentId === 'enquiries' && (
                        <td className="py-2.5 px-3 text-muted-foreground whitespace-nowrap">
                          {rec.qualifiedBy || '—'}
                        </td>
                      )}
                      {departmentId === 'quotations' && (
                        <td className="py-2.5 px-3 font-mono font-medium text-foreground whitespace-nowrap">
                          {rec.budget || '—'}
                        </td>
                      )}
                      {departmentId === 'designs' && (
                        <>
                          <td className="py-2.5 px-3 text-muted-foreground">{rec.siteLocation || '—'}</td>
                          <td className="py-2.5 px-3 whitespace-nowrap">{rec.priority || '—'}</td>
                          <td className="py-2.5 px-3 whitespace-nowrap">{rec.approvalStatus || '—'}</td>
                          <td className="py-2.5 px-3 font-mono text-muted-foreground whitespace-nowrap">{rec.date || '—'}</td>
                        </>
                      )}
                      {departmentId === 'production' && (
                        <td className="py-2.5 px-3 text-muted-foreground whitespace-nowrap">
                          {rec.addedAt ? <time dateTime={rec.addedAt}>{productionAddedTime.format(new Date(rec.addedAt))}</time> : 'Not recorded'}
                        </td>
                      )}
                      <td className="py-2.5 pl-3 whitespace-nowrap" title={rec.sourceStatus}>
                        <StatusBadge department={departmentId} status={rec.status} />
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

            {recordsPager}
        </Card>
      </div>
        </>
      )}

      {((departmentId === 'designs' && !showDroppedDesigns) || (departmentId === 'quotations' && (quotationTab === 'overview' || quotationTab === 'follow_up'))) && attentionDates.length > 0 && (
        <Card className="p-5 space-y-3">
          <div>
            <h3 className="text-sm font-semibold text-foreground">
              {departmentId === 'designs' ? 'Design Customer Approval Dates' : 'Quotation Follow-Ups'}
            </h3>
            <p className="text-xs text-muted-foreground">
              {departmentId === 'designs'
                ? 'Records awaiting customer design approval. Authorised staff can record when approval was requested.'
                : 'Record the last contact date and save remarks for each follow-up.'}
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2 pr-3 font-semibold whitespace-nowrap">Reference</th>
                  <th className="py-2 px-3 font-semibold">Client / Project</th>
                  <th className="py-2 px-3 font-semibold whitespace-nowrap">Status</th>
                  <th className="py-2 pl-3 font-semibold whitespace-nowrap">
                    {attentionDates[0]?.date_label || 'Activity date'}
                  </th>
                  {departmentId === 'quotations' && <th className="py-2 px-3 font-semibold w-[28%]">Remarks</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {attentionDates.map((item) => (
                  <tr key={item.key} className="hover:bg-muted/30">
                    <td className="py-2 pr-3 font-mono font-semibold text-primary whitespace-nowrap">
                      {item.enquiry_id ? (
                        <a
                          href={schedulerEnquiryUrl(item.enquiry_id)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="hover:underline"
                        >
                          {item.reference} <ArrowUpRight className="inline size-3" />
                        </a>
                      ) : (
                        item.reference
                      )}
                    </td>
                    <td className="py-2 px-3">
                      <span className="font-medium text-foreground">{item.client || '—'}</span>
                      {item.project && (
                        <span className="text-muted-foreground"> · {item.project}</span>
                      )}
                    </td>
                    <td className="py-2 px-3 text-muted-foreground whitespace-nowrap">{item.status || '—'}</td>
                    <td className="py-2 pl-3 whitespace-nowrap">
                      <input
                        type="date"
                        aria-label={`${item.date_label || 'Activity date'} for ${item.reference}`}
                        value={item.event_date || ''}
                        disabled={!item.editable || savingAttentionKey === item.key}
                        onChange={(e) => handleSaveAttentionDate(item.key, e.target.value)}
                        className="h-7 rounded border border-border bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
                      />
                    </td>
                    {departmentId === 'quotations' && (
                      <td className="py-2 px-3">
                        <FollowUpRemarks item={item} onSaved={(remarks) =>
                          setAttentionDates((rows) => rows.map((row) => row.key === item.key ? { ...row, remarks } : row))
                        } />
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </PageContainer>
  )
}

function FollowUpRemarks({ item, onSaved }: { item: ApiActionItem; onSaved: (remarks: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const saved = item.remarks || ''

  async function save() {
    if (draft === null || saving) return
    setSaving(true)
    try {
      const result = await saveFollowUpRemarks(item.key, draft)
      onSaved(result.remarks)
      setDraft(null)
      toast.success('Remarks saved', item.reference)
    } catch (error) {
      toast.error('Could not save remarks', error instanceof Error ? error.message : 'Try again.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="flex min-w-56 items-center gap-2">
      <textarea
        aria-label={`Remarks for ${item.reference}`}
        placeholder="Add remarks"
        rows={2}
        maxLength={2000}
        className="min-w-0 flex-1 resize-y rounded border border-border bg-background px-2 py-1 text-xs focus:ring-1 focus:ring-primary"
        disabled={!item.editable || saving}
        value={draft ?? saved}
        onChange={(event) => setDraft(event.target.value === saved ? null : event.target.value)}
      />
      {draft !== null && (
        <Button size="sm" variant="outline" disabled={saving} onClick={save}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
      )}
    </div>
  )
}
