import { useLiveRefresh } from '../../../lib/hooks'
import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus, ArrowLeft, ArrowUpRight, RefreshCw } from 'lucide-react'
import { PageContainer, PageHeader } from '../../../components/shared/PageHeader'
import { Button } from '../../../components/ui/Button'
import { DataTable, type ColumnDef, type QuickFilterTab } from '../../../components/shared/DataTable'
import { StatusBadge } from '../../../components/shared/StatusBadge'
import type { MockDesign } from '../../../data/mockData'
import { designApi, schedulerEnquiryUrl, type Design } from '../../../lib/api'
import { getCachedData, invalidateCache, setCachedData } from '../../../lib/cache'
import { DesignFormModal } from './DesignFormModal'

type DesignRow = MockDesign & { schedulerEnquiryId?: string | null }

function toUiDesign(d: Design): DesignRow {
  const st = (d.status || '').toLowerCase().replaceAll('_', ' ')
  let status: MockDesign['status'] = 'pending'
  if (st.includes('drop')) status = 'dropped'
  else if (st.includes('complet') || st.includes('approve')) status = 'completed'
  else if (st === 'in progress') status = 'in_progress'

  const completionRate =
    status === 'completed'
      ? 100
      : status === 'dropped'
        ? 0
        : d.actual_hours
          ? Math.min(Math.round((Number(d.actual_hours) / 8) * 100), 95)
          : 25
  const versionNum = d.versions?.[0]?.version_number ?? 1

  return {
    id: d.id,
    schedulerEnquiryId: d.source_enquiry_id,
    code: d.design_number,
    enquiryCode: d.enquiry_number || 'Direct',
    title: d.title,
    client: d.enquiry_number ? `Ref: ${d.enquiry_number}` : 'Internal Project',
    designer: d.assigned_designer_name || 'Unassigned',
    version: d.is_read_only ? '—' : `v${versionNum}.0`,
    status,
    dropReason: d.drop_reason || (status === 'dropped' ? d.remarks : null),
    dueDate: d.expected_completion_date || 'TBD',
    completionRate,
    filesCount: d.versions?.length ?? 0,
  }
}

export function DesignsListPage() {
  const navigate = useNavigate()
  const [data, setData] = useState<DesignRow[]>(() => getCachedData<DesignRow[]>('list:designs') || [])
  const [activeTab, setActiveTab] = useState<string>('all')
  const [createModalOpen, setCreateModalOpen] = useState(false)
  const [loading, setLoading] = useState(() => !getCachedData('list:designs'))

  const loadDesigns = useCallback((force = false) => {
    if (force) invalidateCache('list:designs')
    const cached = !force ? getCachedData<DesignRow[]>('list:designs') : null
    if (cached) {
      setData(cached)
      setLoading(false)
    } else {
      setLoading(true)
    }
    designApi
      .listDesigns({ page_size: 2000, compact: true })
      .then((res) => {
        const mapped = (res.items || []).map(toUiDesign)
        setCachedData('list:designs', mapped)
        setData(mapped)
      })
      .catch((err) => {
        console.warn('Could not load live designs from PostgreSQL:', err)
        if (!cached) setData([])
      })
      .finally(() => {
        setLoading(false)
      })
  }, [])

  useLiveRefresh(() => loadDesigns())
  useEffect(() => {
    loadDesigns(false)
  }, [loadDesigns])

  const filterTabs: QuickFilterTab[] = [
    { id: 'all', label: 'All Designs', count: data.length },
    { id: 'in_progress', label: 'In Progress', count: data.filter((d) => d.status === 'in_progress').length },
    { id: 'completed', label: 'Completed', count: data.filter((d) => d.status === 'completed').length },
    { id: 'dropped', label: 'Dropped', count: data.filter((d) => d.status === 'dropped').length, tone: 'danger' },
  ]

  const filteredData =
    activeTab === 'all' ? data : data.filter((d) => d.status === activeTab)

  const openDesign = (row: DesignRow) => {
    if (row.schedulerEnquiryId) window.open(schedulerEnquiryUrl(row.schedulerEnquiryId), '_blank', 'noopener,noreferrer')
    else navigate(`/designs/${row.id}`)
  }

  const columns: ColumnDef<DesignRow>[] = [
    {
      key: 'code',
      header: 'Design Code',
      sortable: true,
      cell: (row) => (
        <button
          type="button"
          onClick={() => openDesign(row)}
          className="font-mono font-bold text-primary hover:underline cursor-pointer"
        >
          {row.code}
        </button>
      ),
    },
    {
      key: 'title',
      header: 'Project Title & Client',
      sortable: true,
      cell: (row) => (
        <div>
          <p className="font-semibold text-foreground">{row.title}</p>
          <p className="text-xs text-muted-foreground">{row.client} · Ref: {row.enquiryCode}</p>
          {row.status === 'dropped' && (
            <p className="mt-1 text-xs font-medium text-danger">
              Dropped reason: {row.dropReason || 'No reason recorded'}
            </p>
          )}
        </div>
      ),
    },
    {
      key: 'designer',
      header: 'Lead Designer',
      sortable: true,
      cell: (row) => <span className="text-xs font-medium text-foreground">{row.designer}</span>,
    },
    {
      key: 'version',
      header: 'Version',
      cell: (row) => (
        <span className="rounded bg-muted px-2 py-0.5 text-xs font-mono font-semibold">{row.version}</span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      sortable: true,
      cell: (row) => <StatusBadge department="designs" status={row.status} showIcon />,
    },
    ...(activeTab === 'dropped'
      ? [
          {
            key: 'dropReason',
            header: 'Why Dropped',
            cell: (row: DesignRow) => (
              <span className="inline-block rounded bg-danger-soft/70 border border-danger/25 px-2 py-0.5 text-xs font-medium text-danger">
                {row.dropReason || 'No reason recorded'}
              </span>
            ),
          } satisfies ColumnDef<DesignRow>,
        ]
      : []),
    {
      key: 'completionRate',
      header: 'Drafting Progress',
      sortable: true,
      cell: (row) => (
        <div className="w-28 space-y-1">
          <div className="flex justify-between text-[11px]">
            <span className="text-muted-foreground">Progress</span>
            <span className="font-bold tabular-nums text-foreground">{row.completionRate}%</span>
          </div>
          <div className="h-1.5 w-full rounded-full bg-muted overflow-hidden">
            <div
              className="h-full bg-dept-designs transition-all"
              style={{ width: `${row.completionRate}%` }}
            />
          </div>
        </div>
      ),
    },
    {
      key: 'dueDate',
      header: 'Target Date',
      sortable: true,
      cell: (row) => <span className="text-xs text-muted-foreground">{row.dueDate}</span>,
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      cell: (row) => (
        <Button
          variant="outline"
          size="sm"
          onClick={() => openDesign(row)}
        >
          Open
          <ArrowUpRight className="size-3.5 ml-1" />
        </Button>
      ),
    },
  ]

  const handleCreateSuccess = (newDesign: MockDesign) => {
    setData((current) => [newDesign, ...current])
  }

  return (
    <PageContainer>
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="sm" onClick={() => navigate('/designs')}>
          <ArrowLeft className="size-3.5 mr-1" />
          Designs Dashboard
        </Button>
      </div>

      <PageHeader
        title="Designs Registry"
        description="CAD drawings, 3D renderings, material finishes, and technical drafting packets."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => loadDesigns(true)} disabled={loading} title="Reload from PostgreSQL">
              <RefreshCw className={`size-3.5 mr-1 ${loading ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </Button>
            <Button variant="primary" size="sm" onClick={() => setCreateModalOpen(true)}>
              <Plus className="size-3.5" />
              <span>New Design</span>
            </Button>
          </div>
        }
      />

      <DataTable
        data={filteredData}
        loading={loading}
        columns={columns}
        keyExtractor={(row) => row.id}
        searchPlaceholder="Search designs by title, code or designer…"
        filterTabs={filterTabs}
        activeFilterTab={activeTab}
        onFilterTabChange={setActiveTab}
        exportFilename="avora_designs_registry.csv"
      />

      <DesignFormModal
        open={createModalOpen}
        onClose={() => setCreateModalOpen(false)}
        onCreateSuccess={handleCreateSuccess}
      />
    </PageContainer>
  )
}
