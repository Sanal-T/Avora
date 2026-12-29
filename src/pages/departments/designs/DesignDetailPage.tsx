import { useLiveRefresh } from '../../../lib/hooks'
import { useState, useEffect } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import {
  ArrowLeft,
  CheckCircle2,
  FileText,
  Ban,
} from 'lucide-react'
import { PageContainer } from '../../../components/shared/PageHeader'
import { Button } from '../../../components/ui/Button'
import { Card } from '../../../components/ui/Card'
import { Dialog } from '../../../components/ui/Dialog'
import { Textarea } from '../../../components/ui/Textarea'
import { Tabs, type TabItem } from '../../../components/ui/Tabs'
import { StatusBadge } from '../../../components/shared/StatusBadge'
import { WorkflowStepper } from '../../../components/shared/WorkflowStepper'
import { ActivityTimeline } from '../../../components/shared/ActivityTimeline'
import { designApi, type Design } from '../../../lib/api'
import { toast } from '../../../lib/toast'

function designFileLink(value: string): string | undefined {
  try {
    const url = new URL(value, window.location.origin)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : undefined
  } catch {
    return undefined
  }
}

const steps = [
  { id: 'Assigned', label: 'Brief Assigned' },
  { id: 'In Progress', label: 'CAD Drafting' },
  { id: 'Completed', label: 'Completed' },
]

export function DesignDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()

  const [design, setDesign] = useState<Design>()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [activeTab, setActiveTab] = useState('overview')
  const [dropModalOpen, setDropModalOpen] = useState(false)
  const [dropReason, setDropReason] = useState('')
  const [dropError, setDropError] = useState('')

  const [revision, setRevision] = useState(0)
  useLiveRefresh(() => setRevision(value => value + 1), Boolean(design?.is_read_only))
  useEffect(() => {
    setDesign(undefined)
    setLoading(true)
  }, [id])
  useEffect(() => {
    if (!id) return
    let active = true
    async function loadDesign(reference: string) {
      try {
        const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(reference)
        const findInList = async () => {
          const res = await designApi.listDesigns({ search: reference, page_size: 100 })
          return res.items.find((item) => item.id === reference || item.design_number === reference)
        }
        const record = isUuid
          ? await designApi.getDesign(reference).catch(findInList)
          : await findInList()
        if (active) setDesign(record)
      } finally {
        if (active) setLoading(false)
      }
    }
    void loadDesign(id).catch(() => {})
    return () => { active = false }
  }, [id, revision])

  if (loading) {
    return (
      <PageContainer>
        <div className="py-16 text-center text-muted-foreground text-sm">
          Loading design specifications from database…
        </div>
      </PageContainer>
    )
  }

  if (!design) {
    return (
      <PageContainer>
        <div className="py-12 text-center">
          <p className="text-base font-semibold">Design record not found</p>
          <Button className="mt-4" onClick={() => navigate('/designs/list')}>
            Back to Registry
          </Button>
        </div>
      </PageContainer>
    )
  }

  const versions = design.versions || []
  const history = design.status_history || []
  const currentVersion = versions[0]?.version_number
  const tabs: TabItem[] = [
    { id: 'overview', label: 'CAD Specifications' },
    { id: 'versions', label: 'Revisions & Versions', count: versions.length },
    { id: 'files', label: 'Drawings & DWG Files', count: versions.length },
    { id: 'history', label: 'Audit Timeline' },
  ]

  const handleStatusChange = async (status: string, reason?: string) => {
    if (design.is_read_only || saving || status === design.status) return
    setSaving(true)
    try {
      const updated = await designApi.updateStatus(design.id, status, reason)
      setDesign((record) => record?.id === updated.id ? updated : record)
      toast.success('Design status updated', status)
      if (status === 'Dropped') {
        setDropModalOpen(false)
        setDropReason('')
        setDropError('')
      }
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not update design status')
    } finally {
      setSaving(false)
    }
  }

  const handleConfirmDrop = async (e: React.FormEvent) => {
    e.preventDefault()
    const trimmed = dropReason.trim()
    if (!trimmed) {
      setDropError('Please enter why this design is being dropped.')
      return
    }
    await handleStatusChange('Dropped', trimmed)
  }

  return (
    <PageContainer>
      <div className="flex items-center justify-between">
        <Link
          to="/designs/list"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="size-3.5" />
          <span>Back to Designs Registry</span>
        </Link>
        <div className="flex items-center gap-2">
          {!design.is_read_only && design.status !== 'Dropped' && (
            <Button
              variant="danger"
              size="sm"
              disabled={saving}
              onClick={() => {
                setDropReason('')
                setDropError('')
                setDropModalOpen(true)
              }}
            >
              <Ban className="size-3.5 mr-1" />
              Drop Design
            </Button>
          )}
          {!design.is_read_only && !['Completed', 'Approved', 'Dropped'].includes(design.status) && (
            <Button
              variant="primary"
              size="sm"
              disabled={saving}
              onClick={() => handleStatusChange('Completed')}
            >
              <CheckCircle2 className="size-3.5 mr-1" />
              Mark Completed
            </Button>
          )}
        </div>
      </div>

      <div className="flex flex-col gap-3 border-b border-border pb-5 md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex items-center gap-3">
            <span className="font-mono text-xl font-bold text-foreground">{design.design_number}</span>
            {currentVersion != null && (
              <span className="font-mono text-xs font-semibold rounded bg-muted px-2 py-0.5">v{currentVersion}</span>
            )}
            <StatusBadge department="designs" status={design.status} showIcon />
          </div>
          <h1 className="mt-1 font-display text-2xl font-bold tracking-tight text-foreground">
            {design.title}
          </h1>
        </div>
      </div>

      <Card className="p-4">
        <WorkflowStepper
          steps={steps}
          currentStep={design.status === 'Approved' ? 'Completed' : design.status}
          onStepClick={design.is_read_only || saving ? undefined : handleStatusChange}
        />
      </Card>

      {design.status === 'Dropped' && (
        <Card className="p-4 border-danger/40 bg-danger-soft/50 text-danger">
          <div className="flex items-start gap-3">
            <Ban className="size-4 mt-0.5 shrink-0" />
            <div className="space-y-1">
              <p className="text-sm font-semibold">Design Dropped</p>
              <p className="text-xs">
                <span className="font-semibold">Why dropped:</span>{' '}
                {design.drop_reason || design.remarks || 'No drop reason recorded.'}
              </p>
            </div>
          </div>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Tabs tabs={tabs} activeTab={activeTab} onChange={setActiveTab} />

          {activeTab === 'overview' && (
            <div className="space-y-4">
              <Card className="p-5">
                <h3 className="text-sm font-semibold text-foreground mb-3">Drafting Scope & Layout Details</h3>
                <p className="text-xs text-muted-foreground leading-relaxed">
                  {design.description || 'No design description recorded.'}
                </p>
                {design.remarks && <p className="mt-2 text-xs text-muted-foreground">{design.remarks}</p>}
              </Card>

              <Card className="p-5">
                <h3 className="text-sm font-semibold text-foreground mb-3">Design Progress</h3>
                <dl className="grid grid-cols-2 gap-3 text-xs">
                  <div><dt className="text-muted-foreground">Approval</dt><dd>{design.approval_status || '—'}</dd></div>
                  <div><dt className="text-muted-foreground">Completed</dt><dd>{design.completed_at?.slice(0, 10) || '—'}</dd></div>
                  <div><dt className="text-muted-foreground">Estimated hours</dt><dd>{design.estimated_hours ?? '—'}</dd></div>
                  <div><dt className="text-muted-foreground">Actual hours</dt><dd>{design.actual_hours ?? '—'}</dd></div>
                </dl>
              </Card>
            </div>
          )}

          {activeTab === 'versions' && (
            <Card className="p-5 space-y-3">
              <h3 className="text-sm font-semibold text-foreground">Revision History</h3>
              <div className="divide-y divide-border text-xs">
                {versions.length === 0 && <p className="text-muted-foreground">No versions recorded.</p>}
                {versions.map((version) => (
                  <div key={version.id} className="py-2.5 flex justify-between items-center gap-3">
                    <div>
                      <span className="font-mono font-bold text-foreground">v{version.version_number}</span>
                      {version.is_approved && <span className="ml-2 text-success">Approved</span>}
                      {version.change_notes && <p className="text-muted-foreground mt-0.5">{version.change_notes}</p>}
                    </div>
                    <span className="text-muted-foreground">{new Date(version.created_at).toLocaleDateString()}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {activeTab === 'files' && (
            <Card className="p-5 space-y-3">
              <h3 className="text-sm font-semibold text-foreground">Design Version Files</h3>
              <div className="divide-y divide-border text-xs">
                {versions.length === 0 && <p className="text-muted-foreground">No version files recorded.</p>}
                {versions.map((version) => {
                  const href = designFileLink(version.file_url)
                  return (
                    <div key={version.id} className="flex items-center gap-2 py-2.5">
                      <FileText className="size-4 shrink-0 text-muted-foreground" />
                      {href ? (
                        <a className="text-primary hover:underline" href={href} target="_blank" rel="noreferrer">{version.file_name}</a>
                      ) : <span>{version.file_name}</span>}
                    </div>
                  )
                })}
              </div>
            </Card>
          )}

          {activeTab === 'history' && (
            <Card className="p-5">
              <h3 className="text-sm font-semibold text-foreground mb-4">Design Activity Log</h3>
              {history.length === 0 ? <p className="text-xs text-muted-foreground">No status changes recorded.</p> : (
                <ActivityTimeline events={history.map((entry) => ({
                  id: entry.id,
                  title: entry.from_status ? `${entry.from_status} → ${entry.to_status}` : entry.to_status,
                  description: entry.notes || undefined,
                  actor: entry.changed_by_name || undefined,
                  timeAgo: new Date(entry.created_at).toLocaleString(),
                }))} />
              )}
            </Card>
          )}
        </div>

        <div className="space-y-4">
          <Card className="p-5 space-y-4">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
              Design Metadata
            </h3>
            <div className="space-y-2.5 text-xs">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Lead Designer:</span>
                <span className="font-semibold text-foreground">{design.assigned_designer_name || 'Unassigned'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Site / Location:</span>
                <span className="font-semibold text-foreground">{design.site_location || '—'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Enquiry Ref:</span>
                <span className="font-mono text-primary">{design.enquiry_number || '—'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Target Date:</span>
                <span className="text-foreground">{design.expected_completion_date || '—'}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Current Version:</span>
                <span className="font-mono font-semibold text-foreground">{currentVersion != null ? `v${currentVersion}` : '—'}</span>
              </div>
            </div>
          </Card>
        </div>
      </div>

      <Dialog
        open={dropModalOpen}
        onClose={() => setDropModalOpen(false)}
        title="Drop Design"
        description="Record why this design is being dropped so it appears in the Dropped section."
      >
        <form onSubmit={handleConfirmDrop} className="space-y-4">
          <Textarea
            label="Why is it dropped?"
            placeholder="e.g. Client cancelled project, budget revised, scope out of bounds..."
            required
            value={dropReason}
            onChange={(e) => {
              setDropReason(e.target.value)
              setDropError('')
            }}
            error={dropError}
          />
          <div className="flex items-center justify-end gap-2 border-t border-border pt-4">
            <Button variant="outline" size="sm" type="button" onClick={() => setDropModalOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button variant="danger" size="sm" type="submit" disabled={saving}>
              <Ban className="size-3.5" />
              <span>{saving ? 'Dropping…' : 'Confirm Drop'}</span>
            </Button>
          </div>
        </form>
      </Dialog>
    </PageContainer>
  )
}
