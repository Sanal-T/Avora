import { useState, useEffect } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import {
  ArrowLeft,
  Mail,
  Phone,
  Building,
  User,
  FilePlus,
} from 'lucide-react'
import { PageContainer } from '../../../components/shared/PageHeader'
import { Button } from '../../../components/ui/Button'
import { Card } from '../../../components/ui/Card'
import { Tabs, type TabItem } from '../../../components/ui/Tabs'
import { StatusBadge } from '../../../components/shared/StatusBadge'
import { WorkflowStepper } from '../../../components/shared/WorkflowStepper'
import { toUiEnquiry } from './enquiryView'
import { useLiveRefresh } from '../../../lib/hooks'
import { apiFetch, enquiryApi, filesApi, getToken, type AttachmentItem, type SchedulerWorkflowEvent } from '../../../lib/api'
import { toast } from '../../../lib/toast'

const steps = [
  { id: 'pending', label: 'Pending Review' },
  { id: 'qualified', label: 'Qualified Spec' },
  { id: 'converted', label: 'Converted to Quote' },
]

export function EnquiryDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const [enquiry, setEnquiry] = useState<ReturnType<typeof toUiEnquiry> | undefined>(undefined)
  const [loading, setLoading] = useState(true)
  const [workflowHistory, setWorkflowHistory] = useState<SchedulerWorkflowEvent[]>([])
  const [readOnly, setReadOnly] = useState(true)
  const [activeTab, setActiveTab] = useState('overview')
  const [notes, setNotes] = useState('')
  const [documents, setDocuments] = useState<AttachmentItem[]>([])
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    if (readOnly || !enquiry || activeTab !== 'documents') return
    let active = true
    filesApi.list('enquiry', enquiry.id)
      .then(items => { if (active) setDocuments(items) })
      .catch(() => { if (active) toast.error('Could not load documents') })
    return () => { active = false }
  }, [activeTab, readOnly, enquiry])

  const [revision, setRevision] = useState(0)
  useLiveRefresh(() => setRevision(value => value + 1), readOnly && !loading)
  useEffect(() => {
    setLoading(true)
    setEnquiry(undefined)
    setDocuments([])
    setActiveTab('overview')
  }, [id])

  useEffect(() => {
    if (!id) return
    let active = true
    async function load(reference: string) {
      let key = reference
      if (!/^[0-9a-f-]{36}$/i.test(reference)) {
        const list = await enquiryApi.list({ search: reference, page_size: 100 })
        const match = list.items.find(item => item.enquiry_number === reference)
        if (!match) throw new Error('Enquiry unavailable')
        key = match.id
      }
      const record = await enquiryApi.get(key)
      if (!active) return
      setNotes(record.remarks || '')
      setReadOnly(Boolean(record.is_read_only))
      setEnquiry(toUiEnquiry(record))
      setWorkflowHistory(record.is_read_only ? record.workflow_history || [] : record.status_history || [])
    }
    load(id).catch(() => {
      if (active) setEnquiry(undefined)
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [id, revision])

  if (loading) {
    return (
      <PageContainer>
        <div className="py-16 text-center text-muted-foreground text-sm">
          Loading enquiry details from database…
        </div>
      </PageContainer>
    )
  }

  if (!enquiry) {
    return (
      <PageContainer>
        <div className="py-12 text-center">
          <p className="text-base font-semibold">Enquiry not found</p>
          <Button className="mt-4" onClick={() => navigate('/enquiries/list')}>
            Back to Registry
          </Button>
        </div>
      </PageContainer>
    )
  }

  const tabs: TabItem[] = [
    { id: 'overview', label: 'Overview' },
    { id: 'related', label: 'Related Records', count: enquiry.related.length },
    { id: 'documents', label: 'Documents' },
    { id: 'history', label: 'History & Timeline' },
    { id: 'notes', label: 'Internal Notes' },
  ]

  const visibleTabs = readOnly ? tabs.filter((tab) => tab.id === 'overview' || tab.id === 'history') : tabs

  const saveNotes = async () => {
    setSaving(true)
    try {
      await apiFetch('/api/enquiries/' + enquiry.id, { method: 'PATCH', body: JSON.stringify({ remarks: notes }) })
      toast.success('Notes saved')
    } catch {
      toast.error('Could not save notes')
    } finally {
      setSaving(false)
    }
  }

  const upload = async (file: File) => {
    setSaving(true)
    try {
      const body = new FormData()
      body.append('file', file)
      const item = await apiFetch<AttachmentItem>('/api/files/upload?entity_type=enquiry&entity_id=' + enquiry.id, {
        method: 'POST', body,
      })
      setDocuments(current => [item, ...current])
    } catch (error) {
      toast.error('Upload failed', error instanceof Error ? error.message : 'Try again.')
    } finally {
      setSaving(false)
    }
  }

  const download = async (file: AttachmentItem) => {
    try {
      const response = await fetch('/api/files/' + file.id + '/download', {
        headers: { Authorization: 'Bearer ' + getToken() },
      })
      if (!response.ok) throw new Error()
      const link = document.createElement('a')
      link.href = URL.createObjectURL(await response.blob())
      link.download = file.file_name
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    } catch {
      toast.error('Download failed')
    }
  }

  const qualifyEnquiry = async () => {
    if (readOnly) return
    try {
      const updated = await enquiryApi.updateStatus(enquiry.id, 'Qualified')
      setEnquiry({ ...toUiEnquiry(updated), related: enquiry.related })
      setWorkflowHistory(updated.status_history || [])
      toast.success('Enquiry qualified', enquiry.code)
    } catch (error) {
      toast.error('Status update failed', error instanceof Error ? error.message : 'Try again.')
    }
  }

  return (
    <PageContainer>
      {/* Top back navigation */}
      <div className="flex items-center justify-between">
        <Link
          to="/enquiries/list"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="size-3.5" />
          <span>Back to Enquiries Registry</span>
        </Link>
        <div className="flex items-center gap-2">
          {!readOnly && enquiry.status === 'pending' && (
            <Button
              variant="outline"
              size="sm"
              onClick={qualifyEnquiry}
            >
              Qualify Enquiry
            </Button>
          )}
          {!readOnly && enquiry.status !== 'converted' && (
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                navigate('/quotations/builder')
              }}
            >
              <FilePlus className="size-3.5" />
              <span>Convert to Quotation</span>
            </Button>
          )}
        </div>
      </div>

      {/* Record Header */}
      <div className="flex flex-col gap-3 border-b border-border pb-5 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex items-center gap-3">
            <span className="font-mono text-xl font-bold text-foreground">{enquiry.code}</span>
            <StatusBadge department="enquiries" status={enquiry.status} showIcon />
          </div>
          <h1 className="mt-1 font-display text-2xl font-bold tracking-tight text-foreground">
            {enquiry.company} · {enquiry.customerName}
          </h1>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {readOnly ? 'Start date' : 'Created'} {enquiry.createdAt} · {enquiry.assignedTo}
            {enquiry.needsReview && <strong className="ml-2 text-amber-700">Workflow needs review in Scheduler</strong>}
          </p>
        </div>
      </div>

      {/* Stepper Workflow Progress Bar */}
      {!readOnly && <Card className="p-4">
        <WorkflowStepper
          steps={steps}
          currentStep={enquiry.status}
        />
      </Card>}

      {/* Main Grid: Tabs Content (Left 2/3) + Summary Panel (Right 1/3) */}
      <div className="grid gap-6 lg:grid-cols-3">
        {/* Left 2 Cols: Tabs Content */}
        <div className="space-y-4 lg:col-span-2">
          <Tabs tabs={visibleTabs} activeTab={activeTab} onChange={setActiveTab} />

          {activeTab === 'overview' && (
            <div className="space-y-4">
              <Card className="p-5">
                <h3 className="text-sm font-semibold text-foreground mb-2">Scope of Work</h3>
                <p className="text-xs text-muted-foreground leading-relaxed">
                  {enquiry.requirement}
                </p>
                {enquiry.sourceStatus && <p className="mt-2 text-sm font-medium">{enquiry.sourceStatus}</p>}
                {enquiry.status === 'dropped' && (
                  <div className="mt-3">
                    <h4 className="text-xs font-semibold">Why dropped?</h4>
                    <p className="whitespace-pre-wrap break-words text-sm text-muted-foreground">
                      {enquiry.dropReason || 'No reason recorded.'}
                    </p>
                  </div>
                )}
              </Card>

              <Card className="p-5">
                <h3 className="text-sm font-semibold text-foreground mb-3">Customer Specifications</h3>
                <dl className="grid grid-cols-2 gap-4 text-xs">
                  <div>
                    <dt className="text-muted-foreground">{readOnly ? 'Quotation amount' : 'Estimated Budget'}</dt>
                    <dd className="font-semibold text-foreground text-sm font-mono mt-0.5">{enquiry.budget}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">{readOnly ? 'Reference' : 'Acquisition Channel'}</dt>
                    <dd className="font-semibold text-foreground mt-0.5">{enquiry.source}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">{readOnly ? 'Designer' : 'Assignee'}</dt>
                    <dd className="font-semibold text-foreground mt-0.5">{enquiry.assignedTo}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">Last Updated</dt>
                    <dd className="font-semibold text-foreground mt-0.5">{enquiry.updatedAt}</dd>
                  </div>
                  {Object.entries(enquiry.details || {}).map(([key, value]) => (
                    <div key={key}>
                      <dt className="text-muted-foreground capitalize">{key.replaceAll('_', ' ')}</dt>
                      <dd className="mt-0.5 whitespace-pre-wrap break-words font-semibold">
                        {value == null || value === '' ? '—'
                          : key === 'is_quote_requested' ? (Number(value) ? 'Yes' : 'No')
                          : key.endsWith('_amount') ? Number(value).toLocaleString('en-IN', { style: 'currency', currency: 'INR' })
                          : key === 'production_added_at' ? new Date(String(value)).toLocaleString('en-IN')
                          : String(value)}
                      </dd>
                    </div>
                  ))}
                </dl>
              </Card>
            </div>
          )}

          {activeTab === 'related' && (
            <Card className="p-5 space-y-3">
              <h3 className="text-sm font-semibold text-foreground">Downstream Department Records</h3>
              {!enquiry.related.length && <p>No linked designs or quotations.</p>}
              {enquiry.related.map(row => (
                <Link key={row.id} className="block text-sm text-primary" to={'/' + row.section + '/' + row.id}>
                  {row.number} · {row.status}
                </Link>
              ))}
            </Card>
          )}

          {activeTab === 'documents' && (
            <Card className="p-5 space-y-3">
              <h3 className="text-sm font-semibold">Attached files</h3>
              <input type="file" aria-label="Upload enquiry document" disabled={saving} onChange={event => {
                const file = event.target.files?.[0]
                if (file) void upload(file)
                event.target.value = ''
              }} />
              {documents.map(file => (
                <button key={file.id} className="block text-sm text-primary" onClick={() => download(file)}>
                  {file.file_name}
                </button>
              ))}
            </Card>
          )}

          {activeTab === 'history' && (
            <Card className="p-5">
              <h3 className="text-sm font-semibold text-foreground mb-4">Lifecycle Audit Events</h3>
              {workflowHistory.length === 0 ? <p className="text-sm text-muted-foreground">No recorded workflow history available.</p> :
                <ul className="space-y-3">{workflowHistory.map((event, index) => (
                  <li key={index} className="border-b border-border pb-2">
                    <p className="text-sm font-medium">{event.from_status ? event.from_status + ' → ' : ''}{event.to_status}</p>
                    <p className="text-xs text-muted-foreground">{event.created_at ? new Date(event.created_at).toLocaleString('en-IN') : 'Date unavailable'}{event.notes && ' · ' + event.notes}</p>
                  </li>
                ))}</ul>}
            </Card>
          )}

          {activeTab === 'notes' && (
            <Card className="p-5 space-y-3">
              <h3 className="text-sm font-semibold text-foreground">Internal Collaboration Notes</h3>
              <textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full h-28 rounded-md border border-input bg-background p-3 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-primary"
              />
              <Button size="sm" variant="primary" disabled={saving} onClick={saveNotes}>
                Save Notes
              </Button>
            </Card>
          )}
        </div>

        {/* Right 1 Col: Summary Panel */}
        <div className="space-y-4">
          <Card className="p-5 space-y-4">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
              Customer Profile
            </h3>
            <div className="space-y-3 text-xs">
              <div className="flex items-center gap-2 text-foreground">
                <Building className="size-4 text-muted-foreground" />
                <span className="font-semibold">{enquiry.company}</span>
              </div>
              <div className="flex items-center gap-2 text-foreground">
                <User className="size-4 text-muted-foreground" />
                <span>{enquiry.customerName}</span>
              </div>
              <div className="flex items-center gap-2 text-muted-foreground">
                <Mail className="size-4" />
                {enquiry.email ? <a href={`mailto:${enquiry.email}`} className="hover:underline">{enquiry.email}</a> : '—'}
              </div>
              <div className="flex items-center gap-2 text-muted-foreground">
                <Phone className="size-4" />
                <span>{enquiry.phone || '—'}</span>
              </div>
            </div>

            <div className="border-t border-border pt-4">
              <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
                Commercial Summary
              </h4>
              <div className="space-y-1.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{readOnly ? 'Quotation amount' : 'Target budget'}</span>
                  <span className="font-mono font-bold text-foreground">{enquiry.budget}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{readOnly ? 'Reference' : 'Lead source'}</span>
                  <span className="text-foreground">{enquiry.source}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{readOnly ? 'Designer' : 'Assignee'}</span>
                  <span className="text-foreground">{enquiry.assignedTo}</span>
                </div>
              </div>
            </div>
          </Card>
        </div>
      </div>
    </PageContainer>
  )
}
