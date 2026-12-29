/**
 * UI View Models representing transformed API entities for departmental views.
 */

export type UiEnquiry = {
  id: string
  code: string
  customerName: string
  company: string
  email: string
  phone: string
  requirement: string
  source: string
  status: 'pending' | 'qualified' | 'converted' | 'dropped'
  dropReason?: string | null
  sourceStatus?: string | null
  budget: string
  assignedTo: string
  createdAt: string
  updatedAt: string
}
export type MockEnquiry = UiEnquiry

export type UiDesign = {
  id: string
  code: string
  enquiryCode: string
  title: string
  client: string
  designer: string
  version: string
  status: 'pending' | 'in_progress' | 'completed' | 'dropped'
  dropReason?: string | null
  dueDate: string
  completionRate: number
  filesCount: number
}
export type MockDesign = UiDesign

export type UiLineItem = {
  id: string
  description: string
  quantity: number
  unitPrice: number
  discountPct: number
  taxPct: number
}
export type MockLineItem = UiLineItem

export type UiQuotation = {
  id: string
  code: string
  enquiryCode: string
  client: string
  title: string
  status: 'pending' | 'approved' | 'converted' | 'rejected'
  version: number
  subtotal: number
  discountTotal: number
  taxTotal: number
  grandTotal: number
  dueDate: string
  author: string
  items: UiLineItem[]
}
export type MockQuotation = UiQuotation

export type UiWorkOrder = {
  id: string
  code: string
  quotationCode: string
  client: string
  title: string
  status: 'active' | 'completed' | 'delayed'
  priority: 'low' | 'medium' | 'high' | 'urgent'
  stage: 'Cutting' | 'Assembly' | 'Finishing' | 'Quality Check' | 'Installation'
  completionRate: number
  leadWorker: string
  startDate: string
  deliveryDate: string
  tasks: { id: string; title: string; completed: boolean }[]
}
export type MockWorkOrder = UiWorkOrder

export type UiFeedback = {
  id: string
  code: string
  workOrderCode: string
  client: string
  category: 'Quality' | 'Timeliness' | 'Communication' | 'Installation' | 'Pricing'
  rating: number | null
  status: 'received' | 'awaiting'
  sentiment: 'positive' | 'neutral' | 'negative' | null
  comments: string
  date: string
}
export type MockFeedback = UiFeedback

export type UiWorker = {
  id: string
  code: string
  name: string
  trade: 'Carpenter' | 'Welder' | 'Electrician' | 'Painter' | 'Installer' | 'Supervisor'
  status: 'available' | 'assigned' | 'unavailable'
  currentAssignment?: string
  phone: string
  efficiencyRating: string
  totalHours: number
}
export type MockWorker = UiWorker

export type UiNotification = {
  id: string
  title: string
  description: string
  category: 'enquiries' | 'designs' | 'quotations' | 'production' | 'feedback'
  timeAgo: string
  read: boolean
  link: string
}
export type MockNotification = UiNotification

