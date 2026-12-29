import { useLiveRefresh } from '../../../lib/hooks'
import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus, ArrowLeft, ArrowUpRight, Calendar, AlertTriangle, RefreshCw } from 'lucide-react'
import { PageContainer, PageHeader } from '../../../components/shared/PageHeader'
import { Button } from '../../../components/ui/Button'
import { DataTable, type ColumnDef, type QuickFilterTab } from '../../../components/shared/DataTable'
import { StatusBadge } from '../../../components/shared/StatusBadge'
import type { MockWorkOrder } from '../../../data/mockData'
import { productionApi, type ConfirmedProductionRecord, type WorkOrder } from '../../../lib/api'
import { WorkOrderFormModal } from './WorkOrderFormModal'

function toUiWorkOrder(wo: WorkOrder): MockWorkOrder {
  const st = (wo.status || '').toLowerCase()
  let status: MockWorkOrder['status'] = 'active'
  if (st.includes('complet')) status = 'completed'
  else if (st.includes('delay')) status = 'delayed'

  let stage: MockWorkOrder['stage'] = 'Assembly'
  if (status === 'completed') stage = 'Installation'
  else if (st.includes('cutting')) stage = 'Cutting'
  else if (st.includes('finish')) stage = 'Finishing'

  const completionRate = status === 'completed' ? 100 : (wo.progress_percentage ?? 0)

  return {
    id: wo.id,
    code: wo.work_order_number,
    quotationCode: wo.quotation_id ? 'Linked' : 'Standard',
    client: wo.customer_company || wo.customer_name || 'Direct Customer',
    title: wo.title,
    status,
    priority: (wo.priority?.toLowerCase() as any) || 'medium',
    stage,
    completionRate,
    leadWorker: wo.responsible_team || 'Unassigned',
    startDate: wo.planned_start_date || wo.actual_start_date || 'In Progress',
    deliveryDate: wo.planned_end_date || 'TBD',
    tasks: (wo.tasks || []).map((t) => ({
      id: t.id,
      title: t.task_name,
      completed: t.status === 'Completed',
    })),
  }
}

type JobRow = MockWorkOrder | {
  id: string
  code: string
  quotationCode: string
  client: string
  title: string
  status: ConfirmedProductionRecord['status_group']
  stage: string
  completionRate: null
  deliveryDate: string
  leadWorker: string
  enquiry: string
}

function toSchedulerJob(row: ConfirmedProductionRecord): JobRow {
  const enquiry = 'ENQ-' + (row.enquiry_number ?? row.enquiry_id)
  return {
    id: row.id,
    code: row.job_card_no || enquiry,
    enquiry,
    quotationCode: row.confirmed_quotation_no || '—',
    client: row.client_name || '—',
    title: row.project_name || enquiry,
    status: row.status_group,
    stage: row.current_workflow_status || row.production_status || '—',
    completionRate: null,
    deliveryDate: '—',
    leadWorker: '—',
  }
}

export function ProductionListPage() {
  const navigate = useNavigate()
  const [data, setData] = useState<JobRow[]>([])
  const [activeTab, setActiveTab] = useState<string>('all')
  const [loading, setLoading] = useState(false)
  const [workOrderModalOpen, setWorkOrderModalOpen] = useState(false)

  const fetchWorkOrders = () => {
    if (!data.length) setLoading(true)
    Promise.all([
      productionApi.listWorkOrders({ page_size: 2000 }),
      productionApi.listProductionEnquiries(),
    ])
      .then(([local, scheduler]) => {
        setData([...(scheduler || []).map(toSchedulerJob), ...local.items.map(toUiWorkOrder)])
      })
      .catch((err) => {
        console.warn('Could not load live work orders from PostgreSQL:', err)
        setData([])
      })
      .finally(() => {
        setLoading(false)
      })
  }

  useEffect(() => {
    fetchWorkOrders()
  }, [])

  useLiveRefresh(fetchWorkOrders, !loading)
  const openJob = (row: JobRow) => navigate('enquiry' in row ? '/enquiries/' + row.enquiry : '/production/' + row.id)
  const todayStr = new Date().toISOString().slice(0, 10)
  const isDelayed = (w: JobRow) =>
    w.status === 'delayed' ||
    (w.status !== 'completed' && w.deliveryDate && w.deliveryDate < todayStr && w.deliveryDate !== 'TBD')

  const filterTabs: QuickFilterTab[] = [
    { id: 'all', label: 'All Work Orders', count: data.length },
    { id: 'active', label: 'Active Shop Floor', count: data.filter((w) => w.status === 'active').length },
    { id: 'delayed', label: 'Delayed / Attention', count: data.filter(isDelayed).length },
    { id: 'completed', label: 'Completed', count: data.filter((w) => w.status === 'completed').length },
  ]

  const filteredData =
    activeTab === 'all'
      ? data
      : activeTab === 'delayed'
      ? data.filter(isDelayed)
      : data.filter((w) => w.status === activeTab)

  const columns: ColumnDef<JobRow>[] = [
    {
      key: 'code',
      header: 'Work Order',
      sortable: true,
      cell: (row) => (
        <button
          type="button"
          onClick={() => openJob(row)}
          className="font-mono font-bold text-primary hover:underline cursor-pointer"
        >
          {row.code}
        </button>
      ),
    },
    {
      key: 'title',
      header: 'Job Title & Client',
      sortable: true,
      cell: (row) => (
        <div>
          <p className="font-semibold text-foreground">{row.title}</p>
          <p className="text-xs text-muted-foreground">{row.client} · Quote: {row.quotationCode}</p>
        </div>
      ),
    },
    {
      key: 'stage',
      header: 'Current Stage',
      sortable: true,
      cell: (row) => (
        <span className="rounded bg-muted px-2 py-0.5 text-xs font-semibold text-foreground">
          {row.stage}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      sortable: true,
      cell: (row) => <StatusBadge department="production" status={row.status} showIcon />,
    },
    {
      key: 'completionRate',
      header: 'Fabrication Progress',
      sortable: true,
      cell: (row) => row.completionRate === null ? '—' : (
        <div className="w-28 space-y-1">
          <div className="flex justify-between text-[11px]">
            <span className="text-muted-foreground">Done</span>
            <span className="font-bold tabular-nums text-foreground">{row.completionRate}%</span>
          </div>
          <div className="h-1.5 w-full rounded-full bg-muted overflow-hidden">
            <div
              className={`h-full transition-all ${row.status === 'delayed' ? 'bg-danger' : 'bg-dept-production'}`}
              style={{ width: `${row.completionRate}%` }}
            />
          </div>
        </div>
      ),
    },
    {
      key: 'leadWorker',
      header: 'Supervisor / Lead',
      sortable: true,
      cell: (row) => <span className="text-xs font-medium text-foreground">{row.leadWorker}</span>,
    },
    {
      key: 'deliveryDate',
      header: 'Target Handover',
      sortable: true,
      cell: (row) => (
        <span className={`text-xs ${row.status === 'delayed' ? 'font-bold text-danger' : 'text-muted-foreground'}`}>
          {row.deliveryDate}
        </span>
      ),
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      cell: (row) => (
        <Button
          variant="outline"
          size="sm"
          onClick={() => openJob(row)}
        >
          View Job
          <ArrowUpRight className="size-3.5 ml-1" />
        </Button>
      ),
    },
  ]

  return (
    <PageContainer>
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="sm" onClick={() => navigate('/production')}>
          <ArrowLeft className="size-3.5 mr-1" />
          Production Dashboard
        </Button>
      </div>

      <PageHeader
        title="Production Work Orders"
        description="Shop floor manufacturing jobs, stage progress, assembly checklist and field installation."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={fetchWorkOrders} disabled={loading}>
              <RefreshCw className={`size-3.5 mr-1 ${loading ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </Button>
            <Button variant="outline" size="sm" onClick={() => navigate('/production/calendar')}>
              <Calendar className="size-3.5 mr-1" />
              <span>Production Calendar</span>
            </Button>
            <Button variant="outline" size="sm" onClick={() => navigate('/production/schedule')}>
              <Calendar className="size-3.5 mr-1" />
              <span>Timeline Schedule</span>
            </Button>
            <Button variant="primary" size="sm" onClick={() => setWorkOrderModalOpen(true)}>
              <Plus className="size-3.5 mr-1" />
              <span>New Work Order</span>
            </Button>
          </div>
        }
      />

      <DataTable
        data={filteredData}
        columns={columns}
        keyExtractor={(row) => row.id}
        searchPlaceholder="Search work orders by title, client or code…"
        filterTabs={filterTabs}
        activeFilterTab={activeTab}
        onFilterTabChange={setActiveTab}
        exportFilename="avora_work_orders.csv"
      />

      <WorkOrderFormModal
        open={workOrderModalOpen}
        onClose={() => setWorkOrderModalOpen(false)}
        onCreateSuccess={(newWo) => {
          setData([newWo, ...data])
        }}
      />
    </PageContainer>
  )
}
