import type { MockEnquiry } from '../../../data/mockData'
import { isDroppedWorkflow, type Enquiry } from '../../../lib/api'

export function toUiEnquiry(e: Enquiry) {
  let uiStatus: MockEnquiry['status'] = 'pending'
  const s = (e.status || '').toLowerCase()
  if (isDroppedWorkflow(e.source_status)) uiStatus = 'dropped'
  else if (s.includes('qualif')) uiStatus = 'qualified'
  else if (s.includes('convert')) uiStatus = 'converted'

  return {
    id: e.id,
    code: e.enquiry_number,
    customerName: e.customer_name || 'Direct Customer',
    company: e.is_read_only ? e.site_location || '—' : e.customer_company || 'Individual',
    email: e.customer_email || '',
    phone: e.customer_phone || '',
    requirement: e.requirement_summary,
    source: e.reference || e.source || 'Direct',
    status: uiStatus,
    sourceStatus: e.source_status,
    dropReason: uiStatus === 'dropped' ? e.drop_reason : null,
    budget: e.estimated_budget != null ? `₹${Number(e.estimated_budget).toLocaleString('en-IN')}` : '—',
    assignedTo: e.assigned_employee_name || 'Unassigned',
    createdAt: (e.start_date || e.created_at || '').slice(0, 16).replace('T', ' '),
    related: e.related_records || [],
    details: e.scheduler_details,
    needsReview: e.workflow_review_required,
    updatedAt: (e.updated_at || '').slice(0, 16).replace('T', ' '),
  }
}
