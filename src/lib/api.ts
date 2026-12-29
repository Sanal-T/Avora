/**
 * Unified API Client for Avora ERP Backend
 */

import { notifyDataMutation } from './cache'

const TOKEN_KEY = 'avora_access_token'
let sessionVersion = 0

function resetSessionRequests(): void {
  sessionVersion++
  inFlightGetRequests.clear()
  notifyDataMutation()
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
  resetSessionRequests()
}

export function removeToken(): void {
  localStorage.removeItem(TOKEN_KEY)
  resetSessionRequests()
}

export class ApiError extends Error {
  status: number
  detail: any

  constructor(status: number, message: string, detail?: any) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

const inFlightGetRequests = new Map<string, Promise<any>>()

export async function apiFetch<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const requestSession = sessionVersion
  const method = (options.method || 'GET').toUpperCase()
  const shareRequest = method === 'GET' && !options.body && !options.signal

  // A caller's abort signal must never cancel another caller's request.
  if (shareRequest) {
    const existing = inFlightGetRequests.get(endpoint)
    if (existing) {
      return existing as Promise<T>
    }
  }

  const executeFetch = async (): Promise<T> => {
    const token = getToken()

    const headers = new Headers(options.headers || {})

    if (!headers.has('Content-Type') && !(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json')
    }

    if (token && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`)
    }

    const url = endpoint.startsWith('http') ? endpoint : endpoint.startsWith('/') ? endpoint : `/api/${endpoint}`
    
    // Add default 20-second timeout if signal not provided
    const controller = !options.signal ? new AbortController() : null
    const timeoutId = controller ? setTimeout(() => controller.abort(), 20000) : null
    const fetchOptions: RequestInit = {
      ...options,
      headers,
      signal: options.signal || controller?.signal,
    }

    let response: Response
    try {
      response = await fetch(url, fetchOptions)
    } finally {
      if (timeoutId) clearTimeout(timeoutId)
    }

    if (requestSession !== sessionVersion) throw new DOMException("Session changed", "AbortError")

    // If unauthorized on a protected route, clear stale token and redirect to login
    if (response.status === 401 && !endpoint.includes('/api/auth/login')) {
      removeToken()
      if (typeof window !== 'undefined' && !window.location.pathname.startsWith('/login')) {
        window.location.assign('/login')
      }
    }

    if (response.status === 204) {
      if (method !== 'GET') notifyDataMutation()
      return {} as T
    }

    const contentType = response.headers.get('content-type') || ''
    const isJson = contentType.includes('application/json')
    const data = response.ok && (contentType.includes('application/pdf') || contentType.includes('spreadsheetml.sheet'))
      ? await response.blob()
      : isJson ? await response.json() : await response.text()

    if (requestSession !== sessionVersion && response.status !== 401) throw new DOMException("Session changed", "AbortError")

    if (!response.ok) {
      const detail = typeof data === 'object' && data !== null && 'detail' in data ? (data as any).detail : data
      const message = typeof detail === 'string' ? detail : (Array.isArray(detail) ? detail.map((d: any) => d.msg || JSON.stringify(d)).join(', ') : `Request failed with status ${response.status}`)
      throw new ApiError(response.status, message, detail)
    }

    if (method !== 'GET' && !endpoint.includes('/api/auth/login')) {
      notifyDataMutation()
    }

    return data as T
  }

  const promise = executeFetch()

  if (shareRequest) {
    inFlightGetRequests.set(endpoint, promise)
    const clearRequest = () => {
      if (inFlightGetRequests.get(endpoint) === promise) inFlightGetRequests.delete(endpoint)
    }
    promise.then(clearRequest, clearRequest)
  }

  return promise
}

// ----------------------------------------------------
// Authentication
// ----------------------------------------------------
export interface UserProfile {
  id: string
  email: string
  full_name: string
  is_active: boolean
  is_superuser: boolean
  roles: string[]
  permissions: string[]
}

export interface TokenResponse {
  access_token: string
  token_type: string
}

export const authApi = {
  async login(email: string, password: string): Promise<TokenResponse> {
    const res = await apiFetch<TokenResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    })
    setToken(res.access_token)
    return res
  },

  async getMe(): Promise<UserProfile> {
    return apiFetch<UserProfile>('/api/auth/me')
  },

  logout(): void {
    const token = getToken()
    removeToken()
    if (token) {
      void fetch('/api/auth/logout', {
        method: 'POST',
        keepalive: true,
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => console.warn('Server sign-out unavailable.'))
    }
  },

  isAuthenticated(): boolean {
    return !!getToken()
  },
}

// ----------------------------------------------------
// Customers
// ----------------------------------------------------
export interface Customer {
  id: string
  customer_code: string
  name: string
  company_name: string | null
  email: string
  phone: string | null
  address: string | null
  tax_id: string | null
  created_at: string
}

export interface CustomerListResponse {
  total: number
  page: number
  page_size: number
  items: Customer[]
}

export interface CustomerCreateInput {
  customer_code?: string
  name: string
  company_name?: string | null
  email: string
  phone?: string | null
  address?: string | null
  tax_id?: string | null
  notes?: string | null
}

export const customerApi = {
  async list(params: { page?: number; page_size?: number; search?: string } = {}): Promise<CustomerListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.search) query.set('search', params.search)
    return apiFetch<CustomerListResponse>(`/api/customers${query.size ? `?${query.toString()}` : ''}`)
  },

  async create(data: CustomerCreateInput): Promise<Customer> {
    return apiFetch<Customer>('/api/customers', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async get(id: string): Promise<Customer> {
    return apiFetch<Customer>(`/api/customers/${id}`)
  },
}

// ----------------------------------------------------
// Enquiries
// ----------------------------------------------------
export interface EnquiryStatusHistory {
  id: string
  from_status: string | null
  to_status: string
  notes: string | null
  created_at: string
  changed_by_name: string | null
}

export interface SchedulerWorkflowEvent {
  from_status: string | null
  to_status: string
  created_at?: string | null
  notes?: string | null
}

export interface Enquiry {
  site_location?: string | null
  start_date?: string | null
  reference?: string | null
  customer_phone?: string | null
  customer_email?: string | null
  remarks?: string | null
  related_records?: { section: 'designs' | 'quotations'; id: string; number: string; status: string }[]
  scheduler_details?: Record<string, string | number | boolean | null> | null
  source_status?: string | null
  workflow_history?: SchedulerWorkflowEvent[]
  workflow_stage_statuses?: Record<string, string>
  workflow_review_required?: boolean
  scheduler_work_id?: string | null
  drop_reason?: string | null
  is_read_only?: boolean
  id: string
  enquiry_number: string
  customer_id: string
  customer_name?: string | null
  customer_company?: string | null
  status: string
  requirement_summary: string
  estimated_budget: number | null
  priority: string
  source: string | null
  assigned_employee_id: string | null
  assigned_employee_name?: string | null
  qualified_by_name?: string | null
  created_at: string
  updated_at: string
  status_history?: EnquiryStatusHistory[]
}

export interface EnquiryListResponse {
  total: number
  page: number
  page_size: number
  items: Enquiry[]
}

export interface EnquiryCreateInput {
  customer_id: string
  requirement_summary: string
  estimated_budget?: number | null
  priority?: string
  source?: string | null
  assigned_employee_id?: string | null
}

export interface QuotationEnquiry {
  id: string
  sl_no: number | null
  source_status: string | null
  workflow_stage_statuses?: Record<string, string>
  client_name: string | null
  project_name: string | null
  quotation_number?: string | null
  quotation_amount?: number | string | null
  remarks?: string | null
}

export function isConfirmedWorkflow(status?: string | null) {
  const value = status?.trim().toLowerCase() || ''
  return value === 'completed' || value === 'work confirmed' || value === 'quote - confirmed' || /^(production|installation|billing|payment|feedback)( - |$)/.test(value)
}

export function isSentQuotation(item: QuotationEnquiry) {
  const current = item.source_status?.trim().toLowerCase() || ''
  const quotation = item.workflow_stage_statuses?.quotation?.toLowerCase() || current
  const quote = item.workflow_stage_statuses?.quote?.toLowerCase() || current
  return ['quotation - send', 'quote sent', 'sent to client', 'sent to costumer', 'sent to customer'].includes(quotation)
    || ['quote - approval pending', 'quote approval pending'].includes(quote)
}

export function isDroppedWorkflow(status?: string | null) {
  return ['dropped', 'drop works', 'quote - dropped'].includes(status?.trim().toLowerCase() || '')
}

export const enquiryApi = {
  async listQuotationEnquiries(dateFrom: string | undefined, dateTo: string | undefined, signal: AbortSignal) {
    const query = new URLSearchParams()
    if (dateFrom) query.set('date_from', dateFrom)
    if (dateTo) query.set('date_to', dateTo)
    const enquiries = new Map<string, QuotationEnquiry>()
    for (let page = 1; ; page++) {
      query.set('page', String(page))
      const result = await apiFetch<{ items: QuotationEnquiry[]; has_more: boolean }>(
        `/api/dashboard/registers/enquiries?${query}`, { signal },
      )
      for (const item of result.items) {
        const status = item.source_status?.trim().toLowerCase()
        if (isConfirmedWorkflow(status) || isSentQuotation(item)) {
          enquiries.set(item.id, item)
        }
      }
      if (!result.has_more || !result.items.length) return [...enquiries.values()]
    }
  },

  async list(params: { page?: number; page_size?: number; status?: string; dashboard_filter?: string; signal?: AbortSignal; search?: string; date_from?: string; date_to?: string; compact?: boolean } = {}): Promise<EnquiryListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.dashboard_filter) query.set('dashboard_filter', params.dashboard_filter)
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<EnquiryListResponse>(`/api/enquiries${query.size ? `?${query.toString()}` : ''}`, { signal: params.signal })
  },

  async create(data: EnquiryCreateInput): Promise<Enquiry> {
    return apiFetch<Enquiry>('/api/enquiries', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async get(id: string): Promise<Enquiry> {
    return apiFetch<Enquiry>(`/api/enquiries/${id}`)
  },

  async updateStatus(id: string, status: string, notes?: string): Promise<Enquiry> {
    return apiFetch<Enquiry>(`/api/enquiries/${id}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status, notes }),
    })
  },
}

// ----------------------------------------------------
// Labour & Workers
// ----------------------------------------------------
export interface Worker {
  id: string
  worker_code: string
  first_name: string
  last_name: string
  phone: string | null
  skill_category: string
  status: string
  daily_rate: number | null
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface WorkerListResponse {
  total: number
  page: number
  page_size: number
  items: Worker[]
}

export interface WorkerCreateInput {
  worker_code?: string
  first_name: string
  last_name: string
  phone?: string | null
  skill_category?: string
  status?: string
  daily_rate?: number | null
}

export interface WorkerUpdateInput {
  first_name?: string
  last_name?: string
  phone?: string | null
  skill_category?: string
  status?: string
  daily_rate?: number | null
  is_active?: boolean
}

export interface LabourAssignment {
  id: string
  labour_request_id?: string | null
  worker_id: string
  worker_name?: string | null
  work_order_id?: string | null
  start_date: string
  end_date?: string | null
  status: string
  created_at: string
}

export interface LabourRequest {
  id: string
  request_number: string
  work_order_id?: string | null
  department_id?: string | null
  required_workers_count: number
  required_date: string
  skill_category: string
  status: string
  notes?: string | null
  created_at: string
  updated_at: string
  assignments?: LabourAssignment[]
}

export interface LabourRequestListResponse {
  total: number
  page: number
  page_size: number
  items: LabourRequest[]
}

export interface LabourSummaryResponse {
  total_workers: number
  available_workers: number
  assigned_workers: number
  pending_requests: number
  utilization_rate: number
}

export const labourApi = {
  async listWorkers(params: { page?: number; page_size?: number; status?: string; search?: string } = {}): Promise<WorkerListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    return apiFetch<WorkerListResponse>(`/api/labour/workers${query.size ? `?${query.toString()}` : ''}`)
  },

  async getWorker(id: string): Promise<Worker> {
    return apiFetch<Worker>(`/api/labour/workers/${id}`)
  },

  async createWorker(data: WorkerCreateInput): Promise<Worker> {
    return apiFetch<Worker>('/api/labour/workers', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateWorker(id: string, data: WorkerUpdateInput): Promise<Worker> {
    return apiFetch<Worker>(`/api/labour/workers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async listRequests(params: { page?: number; page_size?: number; status?: string } = {}): Promise<LabourRequestListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    return apiFetch<LabourRequestListResponse>(`/api/labour/requests${query.size ? `?${query.toString()}` : ''}`)
  },

  async createRequest(data: {
    work_order_id?: string | null
    department_id?: string | null
    required_workers_count: number
    required_date: string
    skill_category: string
    notes?: string
  }): Promise<LabourRequest> {
    return apiFetch<LabourRequest>('/api/labour/requests', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateRequestStatus(id: string, data: { status: string }): Promise<LabourRequest> {
    return apiFetch<LabourRequest>(`/api/labour/requests/${id}/status`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async assignWorker(
    requestId: string,
    data: { worker_id: string; work_order_id?: string | null; start_date: string; end_date?: string | null },
  ): Promise<LabourRequest> {
    return apiFetch<LabourRequest>(`/api/labour/requests/${requestId}/assign`, {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async getLabourSummary(): Promise<LabourSummaryResponse> {
    return apiFetch<LabourSummaryResponse>('/api/labour/summary')
  },
}

// ----------------------------------------------------
// Production / Work Orders
// ----------------------------------------------------
export interface ProductionTask {
  id: string
  work_order_id: string
  task_name: string
  sequence_order: number
  status: string
  assigned_employee_id?: string | null
  assigned_employee_name?: string | null
  planned_hours?: number | null
  actual_hours?: number | null
  completion_notes?: string | null
}

export interface Installation {
  id: string
  site_address: string
  scheduled_date: string
  completed_date?: string | null
  status: string
  assigned_team?: string | null
  lead_installer_name?: string | null
  completion_notes?: string | null
  remarks?: string | null
  signoff_by?: string | null
  signoff_at?: string | null
}

export interface WorkOrder {
  progress_percentage?: number
  responsible_team?: string | null
  id: string
  work_order_number: string
  quotation_id: string | null
  customer_id: string
  title: string
  priority: string
  status: string
  planned_start_date: string | null
  planned_end_date: string | null
  actual_start_date: string | null
  actual_completion_date: string | null
  notes: string | null
  customer_name?: string | null
  customer_company?: string | null
  tasks?: ProductionTask[]
  installations?: Installation[]
  created_at: string
  updated_at: string
}

export interface WorkOrderListResponse {
  total: number
  page: number
  page_size: number
  items: WorkOrder[]
}

export interface ProductionTaskCreateInput {
  task_name: string
  sequence_order?: number
  status?: string
  assigned_employee_id?: string | null
  planned_hours?: number | null
  actual_hours?: number | null
  completion_notes?: string | null
}

export interface ProductionTaskUpdateInput {
  status?: string
  actual_hours?: number | null
  completion_notes?: string | null
}

export interface WorkOrderUpdateInput {
  title?: string
  priority?: string
  planned_start_date?: string | null
  planned_end_date?: string | null
  actual_start_date?: string | null
  notes?: string | null
}

export interface ProductionSummaryResponse {
  total_work_orders: number
  active_work_orders: number
  completed_work_orders: number
  delayed_work_orders: number
  on_time_completion_rate: number
}

export interface WorkOrderCreateInput {
  responsible_team?: string | null
  title: string
  priority?: string
  planned_start_date?: string | null
  planned_end_date?: string | null
  notes?: string | null
  customer_id: string
  quotation_id?: string | null
}

export interface ApiProductionSlot {
  id: string
  code: string
  work_order_id?: string | null
  work_order_code?: string | null
  scheduler_job_id?: string | null
  client: string
  title: string
  bay: string
  stage: string
  start_date: string
  end_date: string
  start_time: string
  end_time: string
  lead_worker: string
  status: 'allocated' | 'in_progress' | 'completed' | 'delayed' | 'maintenance'
  capacity_hours: number
  priority: 'low' | 'medium' | 'high' | 'urgent'
  notes?: string | null
  created_at: string
  updated_at: string
}

export interface ProductionSlotListResponse {
  total: number
  items: ApiProductionSlot[]
}

export interface ProductionSlotCreateInput {
  code?: string
  work_order_id?: string | null
  work_order_code?: string | null
  scheduler_job_id?: string | null
  client: string
  title: string
  bay: string
  stage: string
  start_date: string
  end_date: string
  start_time?: string
  end_time?: string
  lead_worker?: string
  status?: 'allocated' | 'in_progress' | 'completed' | 'delayed' | 'maintenance'
  capacity_hours?: number
  priority?: 'low' | 'medium' | 'high' | 'urgent'
  notes?: string | null
}

export type ProductionSlotUpdateInput = Partial<ProductionSlotCreateInput>

export interface ConfirmedProductionRecord {
  id: string
  enquiry_id: string | null
  enquiry_number: number | null
  job_card_no: string | null
  job_card_date: string | null
  project_name: string | null
  client_name: string | null
  confirmed_quotation_no: string | null
  quotation_amount: number | string | null
  production_status: string | null
  current_workflow_status?: string | null
  status_group: 'active' | 'completed'
  source_created_at: string | null
  remarks: string | null
  record_date: string | null
  added_at: string | null
}

async function listSchedulerProduction(register: 'work-confirmed' | 'production-enquiries', dateFrom?: string, dateTo?: string) {
  const query = new URLSearchParams()
  if (dateFrom) query.set('date_from', dateFrom)
  if (dateTo) query.set('date_to', dateTo)

  const records: ConfirmedProductionRecord[] = []
  for (let page = 1; ; page += 1) {
    query.set('page', String(page))
    const result = await apiFetch<{ items: ConfirmedProductionRecord[]; has_more: boolean; enabled?: boolean }>(
      `/api/dashboard/registers/${register}?${query.toString()}`,
    )
    if (result.enabled === false) return null
    records.push(...result.items)
    if (!result.has_more || !result.items.length) return records
  }
}

export const productionApi = {
  listDashboardJobs(params: { page: number; page_size: number; date_from?: string; date_to?: string; search?: string; dashboard_filter?: string; signal: AbortSignal }) {
    const query = new URLSearchParams({ page: String(params.page), page_size: String(params.page_size) })
    for (const key of ['date_from', 'date_to', 'search', 'dashboard_filter'] as const) {
      const value = params[key]
      if (value) query.set(key, value)
    }
    return apiFetch<{ total: number; workflow: boolean; items: { scheduler: ConfirmedProductionRecord | null; local: WorkOrder | null }[] }>(
      `/api/dashboard/production/jobs?${query}`, { signal: params.signal },
    )
  },

  async listConfirmedWork(dateFrom?: string, dateTo?: string): Promise<ConfirmedProductionRecord[]> {
    return (await listSchedulerProduction('work-confirmed', dateFrom, dateTo)) ?? []
  },

  async listProductionEnquiries(dateFrom?: string, dateTo?: string) {
    try {
      return await listSchedulerProduction('production-enquiries', dateFrom, dateTo)
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404 && error.detail === 'Unknown register')) throw error
      const records = await productionApi.listConfirmedWork(dateFrom, dateTo)
      return records.filter((record) => record.enquiry_id
        && (record.production_status === 'Production' || record.production_status === 'Completed'))
    }
  },

  async listWorkOrders(params: { page?: number; page_size?: number; status?: string; search?: string; date_from?: string; date_to?: string; compact?: boolean } = {}): Promise<WorkOrderListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<WorkOrderListResponse>(`/api/production${query.size ? `?${query.toString()}` : ''}`)
  },

  async createWorkOrder(data: WorkOrderCreateInput): Promise<WorkOrder> {
    return apiFetch<WorkOrder>('/api/production', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateWorkOrder(id: string, data: WorkOrderUpdateInput): Promise<WorkOrder> {
    return apiFetch<WorkOrder>(`/api/production/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async updateWorkOrderStatus(id: string, data: { status: string; notes?: string }): Promise<WorkOrder> {
    return apiFetch<WorkOrder>(`/api/production/${id}/status`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async addProductionTask(id: string, data: ProductionTaskCreateInput): Promise<WorkOrder> {
    return apiFetch<WorkOrder>(`/api/production/${id}/tasks`, {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateTaskStatus(workOrderId: string, taskId: string, data: ProductionTaskUpdateInput): Promise<WorkOrder> {
    return apiFetch<WorkOrder>(`/api/production/${workOrderId}/tasks/${taskId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async getProductionSummary(params: { date_from?: string; date_to?: string } = {}): Promise<ProductionSummaryResponse> {
    const query = new URLSearchParams()
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    return apiFetch<ProductionSummaryResponse>(`/api/production/summary${query.size ? `?${query.toString()}` : ''}`)
  },

  async getWorkOrder(id: string): Promise<WorkOrder> {
    return apiFetch<WorkOrder>(`/api/production/${id}`)
  },

  async listSlots(params: {
    bay?: string
    status?: string
    work_order_id?: string
    date_from?: string
    date_to?: string
  } = {}): Promise<ProductionSlotListResponse> {
    const query = new URLSearchParams()
    if (params.bay && params.bay !== 'all') query.set('bay', params.bay)
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.work_order_id) query.set('work_order_id', params.work_order_id)
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    return apiFetch<ProductionSlotListResponse>(`/api/production/slots${query.size ? `?${query.toString()}` : ''}`)
  },

  async createSlot(data: ProductionSlotCreateInput): Promise<ApiProductionSlot> {
    return apiFetch<ApiProductionSlot>('/api/production/slots', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateSlot(id: string, data: ProductionSlotUpdateInput): Promise<ApiProductionSlot> {
    return apiFetch<ApiProductionSlot>(`/api/production/slots/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async deleteSlot(id: string): Promise<void> {
    await apiFetch<void>(`/api/production/slots/${id}`, {
      method: 'DELETE',
    })
  },
}

// ----------------------------------------------------
// Designs
// ----------------------------------------------------
export interface DesignVersion {
  id: string
  version_number: number
  file_name: string
  file_url: string
  change_notes?: string | null
  is_approved: boolean
  created_at: string
}

export interface DesignStatusHistory {
  id: string
  from_status: string | null
  to_status: string
  notes: string | null
  changed_by_name: string | null
  created_at: string
}

export function schedulerEnquiryUrl(enquiryId: string) {
  return new URL(
    `/enquiries?enquiry=${encodeURIComponent(enquiryId)}`,
    import.meta.env.VITE_SCHEDULER_URL || `http://${window.location.hostname}:5050`,
  ).href
}

export interface Design {
  id: string
  source_enquiry_id?: string | null
  source_status?: string | null
  design_number: string
  enquiry_id: string | null
  enquiry_number?: string | null
  project_id?: string | null
  assigned_designer_id: string | null
  assigned_designer_name?: string | null
  title: string
  description: string | null
  site_location?: string | null
  priority: string
  status: string
  is_read_only?: boolean
  approval_status?: string
  design_value?: number | null
  remarks?: string | null
  drop_reason?: string | null
  estimated_hours: number | null
  actual_hours: number | null
  expected_completion_date: string | null
  completed_at: string | null
  created_at: string
  updated_at: string
  versions?: DesignVersion[]
  status_history?: DesignStatusHistory[]
}

export interface DesignListResponse {
  total: number
  page: number
  page_size: number
  items: Design[]
}

export interface DesignCreateInput {
  title: string
  description?: string | null
  priority?: string
  enquiry_id?: string | null
  assigned_designer_id?: string | null
  estimated_hours?: number | null
  expected_completion_date?: string | null
}

export const designApi = {
  listDesigners() {
    return apiFetch<{ id: string; name: string }[]>('/api/designs/assignees')
  },

  async listDesigns(params: { page?: number; page_size?: number; status?: string; dashboard_filter?: string; signal?: AbortSignal; search?: string; date_from?: string; date_to?: string; compact?: boolean } = {}): Promise<DesignListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.dashboard_filter) query.set('dashboard_filter', params.dashboard_filter)
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<DesignListResponse>(`/api/designs${query.size ? `?${query.toString()}` : ''}`, { signal: params.signal })
  },

  async createDesign(data: DesignCreateInput): Promise<Design> {
    return apiFetch<Design>('/api/designs', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async getDesign(id: string): Promise<Design> {
    return apiFetch<Design>(`/api/designs/${id}`)
  },

  async updateStatus(id: string, status: string, dropReason?: string): Promise<Design> {
    return apiFetch<Design>(`/api/designs/${id}/status`, {
      method: 'POST',
      body: JSON.stringify({
        status,
        ...(dropReason ? { drop_reason: dropReason, notes: dropReason } : {}),
      }),
    })
  },
}

// ----------------------------------------------------
// Quotations
// ----------------------------------------------------
export interface QuotationItemRead {
  id: string
  item_code?: string | null
  description: string
  quantity: number | string
  unit: string
  unit_price: number | string
  total_price: number | string
  sort_order: number
}

export interface QuotationRevisionRead {
  id: string
  revision_number: number
  total_amount: number | string
  change_summary?: string | null
  snapshot?: {
    currency: string
    subtotal: number | string
    discount_amount: number | string
    tax_amount: number | string
    items: QuotationItemRead[]
  } | null
  created_at: string
}

export interface QuotationItemCreateInput {
  item_code?: string | null
  description: string
  quantity: number
  unit?: string
  unit_price: number
  sort_order?: number
}

export interface QuotationCreateInput {
  enquiry_id?: string | null
  customer_id: string
  discount_rate?: number
  tax_rate?: number
  valid_until?: string | null
  currency?: string
  items: QuotationItemCreateInput[]
}

export interface QuotationUpdateInput {
  discount_rate?: number
  tax_rate?: number
  valid_until?: string | null
  currency?: string
  items?: QuotationItemCreateInput[]
}

export interface QuotationRevisionCreateInput {
  change_summary: string
  items: QuotationItemCreateInput[]
  discount_rate?: number
  tax_rate?: number
}

export interface QuotationStatusUpdateInput {
  status: string
  rejection_reason?: string | null
  notes?: string | null
}

export interface Quotation {
  options?: { label: string; total: number | string | null }[]
  option_index?: number | null
  saved_option_index?: number | null
  project_name?: string | null
  sent_date?: string | null
  sections?: { title: string; rows: Record<string, string>[] }[]
  is_read_only?: boolean
  source_quote_id?: string | null
  source_row_revision?: string | null
  id: string
  quotation_number: string
  revision_number: number
  enquiry_id: string | null
  enquiry_number?: string | null
  customer_id: string
  customer_name?: string | null
  customer_company?: string | null
  status: string
  subtotal: number | string
  discount_rate: number | string
  discount_amount: number | string
  tax_rate: number | string
  tax_amount: number | string
  total_amount: number | string
  valid_until: string | null
  approved_value?: number | string | null
  approved_at?: string | null
  rejection_reason?: string | null
  remarks?: string | null
  currency: string
  created_at: string
  updated_at: string
  items?: QuotationItemRead[]
  revisions?: QuotationRevisionRead[]
  has_work_order?: boolean
}

export interface QuotationListResponse {
  total: number
  page: number
  page_size: number
  items: Quotation[]
}

export const quotationApi = {
  async listQuotations(params: { page?: number; page_size?: number; status?: string; dashboard_filter?: string; signal?: AbortSignal; search?: string; date_from?: string; date_to?: string; compact?: boolean } = {}): Promise<QuotationListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.dashboard_filter) query.set('dashboard_filter', params.dashboard_filter)
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<QuotationListResponse>(`/api/quotations${query.size ? `?${query.toString()}` : ''}`, { signal: params.signal })
  },

  async getQuotation(id: string): Promise<Quotation> {
    return apiFetch<Quotation>(`/api/quotations/${id}`)
  },

  async createQuotation(data: QuotationCreateInput): Promise<Quotation> {
    return apiFetch<Quotation>('/api/quotations', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateQuotation(id: string, data: QuotationUpdateInput): Promise<Quotation> {
    return apiFetch<Quotation>(`/api/quotations/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async updateQuotationStatus(id: string, data: QuotationStatusUpdateInput): Promise<Quotation> {
    return apiFetch<Quotation>(`/api/quotations/${id}/status`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async createRevision(id: string, data: QuotationRevisionCreateInput): Promise<Quotation> {
    return apiFetch<Quotation>(`/api/quotations/${id}/revisions`, {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async convertToWorkOrder(id: string): Promise<{ message: string; work_order_id: string; work_order_number: string }> {
    return apiFetch<{ message: string; work_order_id: string; work_order_number: string }>(`/api/quotations/${id}/convert-to-work-order`, {
      method: 'POST',
    })
  },


}

// ----------------------------------------------------
// Feedback
// ----------------------------------------------------
export interface Feedback {
  is_read_only?: boolean
  id: string
  source_system?: string | null
  customer_id: string
  customer_name?: string | null
  customer_company?: string | null
  work_order_id: string | null
  work_order_number?: string | null
  project_id?: string | null
  category: string
  rating: number | null
  comments: string | null
  suggestions?: string | null
  complaints?: string | null
  internal_review?: string | null
  status: string
  resolution_notes?: string | null
  received_at: string | null
  resolved_at: string | null
  created_at: string
  updated_at: string
}

export interface FeedbackCreateInput {
  customer_id: string
  work_order_id?: string | null
  category?: string
  rating?: number | null
  comments?: string | null
}

export interface FeedbackUpdateInput {
  status?: string
  rating?: number | null
  comments?: string | null
  resolution_notes?: string | null
}

export interface FeedbackListResponse {
  total: number
  page: number
  page_size: number
  items: Feedback[]
}

export interface FeedbackSummaryResponse {
  total_feedback: number
  received_feedback: number
  awaiting_feedback: number
  response_rate: number
}

export const feedbackApi = {
  async listFeedback(params: { page?: number; page_size?: number; status?: string; category?: string; date_from?: string; date_to?: string; signal?: AbortSignal } = {}): Promise<FeedbackListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.category) query.set('category', params.category)
    if (params.date_from) query.set('date_from', params.date_from)
    if (params.date_to) query.set('date_to', params.date_to)
    return apiFetch<FeedbackListResponse>(`/api/feedback${query.size ? `?${query.toString()}` : ''}`, { signal: params.signal })
  },

  async getFeedback(id: string): Promise<Feedback> {
    return apiFetch<Feedback>(`/api/feedback/${id}`)
  },

  async createFeedback(data: FeedbackCreateInput): Promise<Feedback> {
    return apiFetch<Feedback>('/api/feedback', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  async updateFeedback(id: string, data: FeedbackUpdateInput): Promise<Feedback> {
    return apiFetch<Feedback>(`/api/feedback/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    })
  },

  async getFeedbackSummary(): Promise<FeedbackSummaryResponse> {
    return apiFetch<FeedbackSummaryResponse>('/api/feedback/summary')
  },
}

export interface AppNotification {
  id: string
  recipient_id: string
  title: string
  message: string
  link?: string | null
  is_read: boolean
  category: string
  created_at: string
}

export interface NotificationListResponse {
  total: number
  items: AppNotification[]
}

export const notificationsApi = {
  async listNotifications(unreadOnly = false): Promise<NotificationListResponse> {
    return apiFetch<NotificationListResponse>(`/api/notifications${unreadOnly ? '?unread_only=true' : ''}`)
  },

  async markRead(id: string): Promise<AppNotification> {
    return apiFetch<AppNotification>(`/api/notifications/${id}/read`, {
      method: 'PATCH',
    })
  },

  async markAllRead(): Promise<{ status: string; marked_read: number }> {
    return apiFetch<{ status: string; marked_read: number }>('/api/notifications/read-all', {
      method: 'PATCH',
    })
  },
}

export interface QuotationReviewMessage {
  id: string
  author_name: string
  author_system: 'avora' | 'quotation'
  kind: 'comment' | 'revision' | 'resubmitted'
  body: string
  option_label: string | null
  state: 'required' | 'submitted' | 'approved' | null
  created_at: string
}

export interface QuotationReviewNotification {
  id: string
  is_read: boolean
  quote_number: string
  avora_quote_id: string | null
  kind: QuotationReviewMessage['kind']
  author_name: string
  body: string
  created_at: string
}

export const quotationReviewApi = {
  list: (id: string) => apiFetch<QuotationReviewMessage[]>(`/api/quotation-reviews/quotes/${id}`),
  post: (id: string, data: { message_id: string; kind: 'comment' | 'revision'; body: string; option_index: number | null; row_revision?: string | null }) =>
    apiFetch<QuotationReviewMessage[]>(`/api/quotation-reviews/quotes/${id}`, { method: 'POST', body: JSON.stringify(data) }),
  notifications: () => apiFetch<QuotationReviewNotification[]>('/api/quotation-reviews/notifications'),
  markRead: (id: string) => apiFetch(`/api/quotation-reviews/notifications/${id}`, { method: 'PATCH' }),
}


// ----------------------------------------------------
// Projects
// ----------------------------------------------------
export interface ProjectMilestone {
  id: string
  project_id: string
  title: string
  due_date: string | null
  completed_at: string | null
  status: string
  remarks: string | null
}

export interface ProjectTimelineEvent {
  event_type: string
  title: string
  description: string | null
  timestamp: string
  actor: string | null
  entity_type: string
  entity_id: string
}

export interface Project {
  id: string
  project_number: string
  name: string
  customer_id: string
  enquiry_id: string | null
  approved_quotation_id: string | null
  site_location: string | null
  project_value: number | string
  approval_date: string | null
  start_date: string | null
  expected_completion_date: string | null
  actual_completion_date: string | null
  priority: string
  status: string
  remarks: string | null
  customer_name?: string | null
  customer_company?: string | null
  enquiry_number?: string | null
  quotation_number?: string | null
  project_manager_name?: string | null
  milestones?: ProjectMilestone[]
  created_at: string
  updated_at: string
}

export interface ProjectListResponse {
  total: number
  items: Project[]
  page: number
  page_size: number
}

export const projectApi = {
  async list(params: { page?: number; page_size?: number; status?: string; search?: string; compact?: boolean } = {}): Promise<ProjectListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<ProjectListResponse>(`/api/projects${query.size ? `?${query.toString()}` : ''}`)
  },
  async get(id: string): Promise<Project> {
    return apiFetch<Project>(`/api/projects/${id}`)
  },
  async updateStatus(id: string, status: string, notes?: string): Promise<Project> {
    return apiFetch<Project>(`/api/projects/${id}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status, notes }),
    })
  },
  async getTimeline(id: string): Promise<ProjectTimelineEvent[]> {
    return apiFetch<ProjectTimelineEvent[]>(`/api/projects/${id}/timeline`)
  },
  async addMilestone(id: string, data: { title: string; due_date?: string | null; remarks?: string }): Promise<Project> {
    return apiFetch<Project>(`/api/projects/${id}/milestones`, {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },
}

// ----------------------------------------------------
// Accounts
// ----------------------------------------------------
export interface Invoice {
  id: string
  invoice_number: string
  invoice_date: string
  due_date: string | null
  invoice_amount: number | string
  tax_amount: number | string
  total_amount: number | string
  amount_received: number | string
  outstanding_amount: number | string
  status: string
  remarks: string | null
}

export interface Payment {
  id: string
  invoice_id: string | null
  payment_date: string
  amount: number | string
  payment_method: string
  reference_number: string | null
  remarks: string | null
  recorded_by_name: string | null
}

export interface AccountsRecord {
  id: string
  accounts_number: string
  project_id: string
  work_order_id: string | null
  production_completion_date: string | null
  accounts_transfer_date: string | null
  status: string
  total_invoiced: number | string
  total_received: number | string
  outstanding_amount: number | string
  remarks: string | null
  closed_at: string | null
  project_number?: string | null
  project_name?: string | null
  customer_name?: string | null
  invoices?: Invoice[]
  payments?: Payment[]
}

export interface AccountsListResponse {
  total: number
  items: AccountsRecord[]
  page: number
  page_size: number
}

export type SchedulerLedger = 'work-confirmed' | 'purchases' | 'billing'

export interface SchedulerLedgerEntry {
  id: number
  purchase_destination?: string | null
  site_name?: string | null
  document_index?: number | null
  reference: string | null
  document_number: string | null
  party_name: string
  description: string | null
  amount: string | null
  paid: string | null
  balance: string | null
  status: string | null
  record_date: string | null
  due_date: string | null
}

export const accountsApi = {
  listSchedulerLedger(ledger: SchedulerLedger, { dateFrom, dateTo, signal }: { dateFrom?: string; dateTo?: string; signal?: AbortSignal } = {}) {
    const query = new URLSearchParams()
    if (dateFrom) query.set('date_from', dateFrom)
    if (dateTo) query.set('date_to', dateTo)
    return apiFetch<SchedulerLedgerEntry[]>(`/api/accounts/scheduler/${ledger}${query.size ? `?${query}` : ''}`, { signal })
  },
  async list(params: { page?: number; page_size?: number; status?: string; search?: string; compact?: boolean } = {}): Promise<AccountsListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<AccountsListResponse>(`/api/accounts${query.size ? `?${query.toString()}` : ''}`)
  },
  async get(id: string): Promise<AccountsRecord> {
    return apiFetch<AccountsRecord>(`/api/accounts/${id}`)
  },
  async updateStatus(id: string, status: string, remarks?: string): Promise<AccountsRecord> {
    return apiFetch<AccountsRecord>(`/api/accounts/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status, remarks }),
    })
  },
  async createInvoice(id: string, data: { invoice_amount: number; tax_amount?: number; due_date?: string | null; remarks?: string }): Promise<AccountsRecord> {
    return apiFetch<AccountsRecord>(`/api/accounts/${id}/invoices`, {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },
  async recordPayment(id: string, data: { invoice_id?: string | null; amount: number; payment_method?: string; reference_number?: string; remarks?: string }): Promise<AccountsRecord> {
    return apiFetch<AccountsRecord>(`/api/accounts/${id}/payments`, {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },
}

// ----------------------------------------------------
// Communications
// ----------------------------------------------------
export interface CommunicationMessage {
  id: string
  sender_name: string | null
  message: string
  created_at: string
}

export interface Communication {
  id: string
  communication_number: string
  project_id: string | null
  from_department_id: string | null
  to_department_id: string | null
  type: string
  subject: string
  description: string
  priority: string
  status: string
  project_number?: string | null
  from_department_name?: string | null
  to_department_name?: string | null
  created_by_name?: string | null
  messages?: CommunicationMessage[]
  created_at: string
}

export interface CommunicationListResponse {
  total: number
  items: Communication[]
  page: number
  page_size: number
}

export const communicationApi = {
  async list(params: { page?: number; page_size?: number; status?: string; search?: string; compact?: boolean } = {}): Promise<CommunicationListResponse> {
    const query = new URLSearchParams()
    if (params.page) query.set('page', params.page.toString())
    if (params.page_size) query.set('page_size', params.page_size.toString())
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.search) query.set('search', params.search)
    if (params.compact) query.set('compact', 'true')
    return apiFetch<CommunicationListResponse>(`/api/communications${query.size ? `?${query.toString()}` : ''}`)
  },
  async create(data: { project_id?: string | null; from_department_id?: string; to_department_id?: string; type: string; subject: string; description: string; priority?: string }): Promise<Communication> {
    return apiFetch<Communication>('/api/communications', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },
  async updateStatus(id: string, status: string): Promise<Communication> {
    return apiFetch<Communication>(`/api/communications/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    })
  },
  async addMessage(id: string, message: string): Promise<Communication> {
    return apiFetch<Communication>(`/api/communications/${id}/messages`, {
      method: 'POST',
      body: JSON.stringify({ message }),
    })
  },
}

export interface AttachmentItem {
  id: string
  file_name: string
  file_size: number
  mime_type: string
  created_at: string
}

export const filesApi = {
  async list(entityType: string, entityId: string): Promise<AttachmentItem[]> {
    return apiFetch<AttachmentItem[]>(
      `/api/files?entity_type=${encodeURIComponent(entityType)}&entity_id=${encodeURIComponent(entityId)}`,
    )
  },
  async batch(entityType: string, entityIds: string[]): Promise<Record<string, AttachmentItem[]>> {
    if (!entityIds.length) return {}
    return apiFetch<Record<string, AttachmentItem[]>>(
      `/api/files/batch?entity_type=${encodeURIComponent(entityType)}&entity_ids=${encodeURIComponent(entityIds.join(','))}`,
    )
  },
}

// ----------------------------------------------------
// Reports
// ----------------------------------------------------
export const reportsApi = {
  async getSummary(dateFrom?: string, dateTo?: string): Promise<any> {
    const query = new URLSearchParams()
    if (dateFrom) query.set('date_from', dateFrom)
    if (dateTo) query.set('date_to', dateTo)
    return apiFetch<any>(`/api/reports/summary${query.size ? `?${query.toString()}` : ''}`)
  },
}
