import { lazy, Suspense, useState, useEffect, useCallback, useRef } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useMatch, useNavigate, useParams } from 'react-router-dom'
import { AppShell } from './components/layout/AppShell'
import { AvoraIntro } from './components/layout/AvoraIntro'
import { MainDashboard } from './pages/dashboard/MainDashboard'
import { InProgressPage } from './pages/dashboard/InProgressPage'
import { DepartmentDashboardPage } from './pages/departments/DepartmentDashboardPage'
import { EnquiryFormModal } from './pages/departments/enquiries/EnquiryFormModal'
import { DesignFormModal } from './pages/departments/designs/DesignFormModal'
import { WorkOrderFormModal } from './pages/departments/production/WorkOrderFormModal'
import { NotFoundPage } from './pages/system/NotFoundPage'
import { ForbiddenPage } from './pages/system/ForbiddenPage'
import { type RangeKey } from './data/dashboard'
import {
  getCachedOverview,
  getDashboardOverview,
  type DashboardOverviewResponse,
} from './data/dashboardApi'

const EnquiriesListPage = lazy(() => import('./pages/departments/enquiries/EnquiriesListPage').then((m) => ({ default: m.EnquiriesListPage })))
const DesignsListPage = lazy(() => import('./pages/departments/designs/DesignsListPage').then((m) => ({ default: m.DesignsListPage })))
const QuotationsListPage = lazy(() => import('./pages/departments/quotations/QuotationsListPage').then((m) => ({ default: m.QuotationsListPage })))
const ProductionListPage = lazy(() => import('./pages/departments/production/ProductionListPage').then((m) => ({ default: m.ProductionListPage })))
const FeedbackListPage = lazy(() => import('./pages/departments/feedback/FeedbackListPage').then((m) => ({ default: m.FeedbackListPage })))
const EnquiryDetailPage = lazy(() => import('./pages/departments/enquiries/EnquiryDetailPage').then((m) => ({ default: m.EnquiryDetailPage })))
const DesignDetailPage = lazy(() => import('./pages/departments/designs/DesignDetailPage').then((m) => ({ default: m.DesignDetailPage })))
const QuotationDetailPage = lazy(() => import('./pages/departments/quotations/QuotationDetailPage').then((m) => ({ default: m.QuotationDetailPage })))
const QuotationBuilderPage = lazy(() => import('./pages/departments/quotations/QuotationBuilderPage').then((m) => ({ default: m.QuotationBuilderPage })))
const WorkOrderDetailPage = lazy(() => import('./pages/departments/production/WorkOrderDetailPage').then((m) => ({ default: m.WorkOrderDetailPage })))
const ProductionSchedulePage = lazy(() => import('./pages/departments/production/ProductionSchedulePage').then((m) => ({ default: m.ProductionSchedulePage })))
const FeedbackDetailPage = lazy(() => import('./pages/departments/feedback/FeedbackDetailPage').then((m) => ({ default: m.FeedbackDetailPage })))
const ProjectsListPage = lazy(() => import('./pages/departments/projects/ProjectsListPage').then((m) => ({ default: m.ProjectsListPage })))
const ProjectDetailPage = lazy(() => import('./pages/departments/projects/ProjectDetailPage').then((m) => ({ default: m.ProjectDetailPage })))
const AccountsListPage = lazy(() => import('./pages/departments/accounts/AccountsListPage').then((m) => ({ default: m.AccountsListPage })))
const AccountsDetailPage = lazy(() => import('./pages/departments/accounts/AccountsDetailPage').then((m) => ({ default: m.AccountsDetailPage })))
const CommunicationsListPage = lazy(() => import('./pages/departments/communications/CommunicationsListPage').then((m) => ({ default: m.CommunicationsListPage })))
const ReportsPage = lazy(() => import('./pages/reports/ReportsPage').then((m) => ({ default: m.ReportsPage })))
const LoginPage = lazy(() => import('./pages/auth/LoginPage').then((m) => ({ default: m.LoginPage })))

function DepartmentRedirect() {
  const { id } = useParams<{ id: string }>()
  return <Navigate to={`/${id}`} replace />
}

function AppShellInner({
  rangeId,
  setRangeId,
  overview,
  refresh,
  replayIntro,
  setEnquiryModalOpen,
  setDesignModalOpen,
  setWorkOrderModalOpen,
}: {
  rangeId: RangeKey
  setRangeId: (r: RangeKey) => void
  overview: DashboardOverviewResponse & { loading?: boolean; error?: boolean }
  refresh: (force?: boolean) => void
  replayIntro: () => void
  setEnquiryModalOpen: (open: boolean) => void
  setDesignModalOpen: (open: boolean) => void
  setWorkOrderModalOpen: (open: boolean) => void
}) {
  const navigate = useNavigate()
  const inAccounts = !!useMatch('/accounts/*')
  const [accountsRange, setAccountsRange] = useState<RangeKey>('all')
  useEffect(() => {
    if (!inAccounts) setAccountsRange('all')
  }, [inAccounts])

  return (
    <AppShell
      rangeId={inAccounts ? accountsRange : rangeId}
      onRangeChange={inAccounts ? setAccountsRange : setRangeId}
      onRefresh={() => {
        replayIntro()
        refresh(true)
      }}
      onOpenCreateModal={(type) => {
        if (type === 'enquiry') setEnquiryModalOpen(true)
        else if (type === 'design') setDesignModalOpen(true)
        else if (type === 'workOrder') setWorkOrderModalOpen(true)
      }}
    >
      <Suspense fallback={<div className="p-8 text-center text-xs text-muted-foreground">Loading view…</div>}>
        <Routes>
          {/* Main Dashboard */}
          <Route
            path="/"
            element={
              <MainDashboard
                overview={overview}
                rangeId={rangeId}
                onRefresh={(force = true) => refresh(force)}
              />
            }
          />
          <Route path="/in-progress" element={<InProgressPage rangeId={rangeId} />} />

          {/* Legacy route compatibility */}
          <Route path="/departments/:id" element={<DepartmentRedirect />} />

          {/* Department Dashboards */}
          <Route
            path="/enquiries"
            element={
              <DepartmentDashboardPage
                key="enquiries"
                departmentId="enquiries"
                rangeId={rangeId}
                onOpenCreate={() => setEnquiryModalOpen(true)}
              />
            }
          />
          <Route path="/enquiries/list" element={<EnquiriesListPage />} />

          <Route
            path="/designs"
            element={
              <DepartmentDashboardPage
                key="designs"
                departmentId="designs"
                rangeId={rangeId}
                onOpenCreate={() => setDesignModalOpen(true)}
              />
            }
          />
          <Route path="/designs/list" element={<DesignsListPage />} />

          <Route
            path="/quotations"
            element={
              <DepartmentDashboardPage
                key="quotations"
                departmentId="quotations"
                rangeId={rangeId}
                onOpenCreate={() => navigate('/quotations/builder')}
              />
            }
          />
          <Route path="/quotations/list" element={<QuotationsListPage />} />

          <Route
            path="/production"
            element={
              <DepartmentDashboardPage
                key="production"
                departmentId="production"
                rangeId={rangeId}
                onOpenCreate={() => setWorkOrderModalOpen(true)}
              />
            }
          />
          <Route path="/production/calendar" element={<Navigate to="/production?tab=calendar" replace />} />
          <Route path="/production/list" element={<ProductionListPage />} />

          <Route
            path="/feedback"
            element={
              <DepartmentDashboardPage
                key="feedback"
                departmentId="feedback"
                rangeId={rangeId}
                onOpenCreate={() => navigate('/feedback/list')}
              />
            }
          />
          <Route path="/enquiries/:id" element={<EnquiryDetailPage />} />
          <Route path="/designs/:id" element={<DesignDetailPage />} />
          <Route path="/quotations/:id" element={<QuotationDetailPage />} />
          <Route path="/quotations/builder" element={<QuotationBuilderPage />} />
          <Route path="/production/:id" element={<WorkOrderDetailPage />} />
          <Route path="/production/schedule" element={<ProductionSchedulePage />} />
          <Route path="/feedback/list" element={<FeedbackListPage />} />
          <Route path="/feedback/:id" element={<FeedbackDetailPage />} />

          {/* Projects, Accounts, Communications & Reports */}
          <Route path="/projects" element={<ProjectsListPage />} />
          <Route path="/projects/list" element={<ProjectsListPage />} />
          <Route path="/projects/:id" element={<ProjectDetailPage />} />

          <Route path="/accounts" element={<AccountsListPage rangeId={accountsRange} />} />
          <Route path="/accounts/list" element={<AccountsListPage rangeId={accountsRange} />} />
          <Route path="/accounts/:id" element={<AccountsDetailPage />} />

          <Route path="/communications" element={<CommunicationsListPage />} />
          <Route path="/communications/list" element={<CommunicationsListPage />} />

          <Route path="/reports" element={<ReportsPage rangeId={rangeId} />} />
          <Route path="/sync" element={<Navigate to="/" replace />} />

          {/* System & Error Pages */}
          <Route path="/403" element={<ForbiddenPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </Suspense>
    </AppShell>
  )
}

export default function App() {
  const [introVisible, setIntroVisible] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const finishIntro = useCallback(() => setIntroVisible(false), [])
  const replayIntro = () => {
    if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) setIntroVisible(true)
  }
  const [rangeId, setRangeId] = useState<RangeKey>('month')
  const [overview, setOverview] = useState<DashboardOverviewResponse & { loading?: boolean; error?: boolean }>({
    source: 'database',
    departments: [],
    loading: true,
    error: false,
  })

  // Modals state for top-level trigger
  const [enquiryModalOpen, setEnquiryModalOpen] = useState(false)
  const [designModalOpen, setDesignModalOpen] = useState(false)
  const [workOrderModalOpen, setWorkOrderModalOpen] = useState(false)

  const lastRequest = useRef(0)
  const refresh = useCallback((force = false) => {
    // If cached data is already available and not forcing a manual refresh, show it instantly
    const request = ++lastRequest.current
    const cached = getCachedOverview(rangeId)
    if (cached && !force) {
      setOverview({ ...cached, loading: false, error: false })
      return
    }

    setOverview((current) => ({ ...current, loading: true, error: false }))
    getDashboardOverview({ rangeId, forceRefresh: force })
      .then((data) => {
        if (request !== lastRequest.current) return
        setOverview({
          ...data,
          loading: false,
          error: false,
        })
      })
      .catch(() => {
        if (request !== lastRequest.current) return
        setOverview((current) => ({
          ...current,
          loading: false,
          error: true,
        }))
      })
  }, [rangeId])

  useEffect(() => {
    refresh(false)
    const refreshVisible = () => {
      if (!document.hidden && window.location.pathname === '/') refresh(true)
    }
    const timer = window.setInterval(refreshVisible, 30000)
    document.addEventListener('visibilitychange', refreshVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refreshVisible)
    }
  }, [refresh])

  useEffect(() => {
    const onLoginSuccess = () => {
      refresh(true)
    }
    window.addEventListener('avora:login-success', onLoginSuccess)
    return () => window.removeEventListener('avora:login-success', onLoginSuccess)
  }, [refresh])

  return (
    <BrowserRouter>
      {introVisible && <AvoraIntro onFinish={finishIntro} />}
      <div inert={introVisible}>
        <Suspense fallback={<div className="p-8 text-center text-xs text-muted-foreground">Loading…</div>}>
          <Routes>
            {/* Auth standalone screen */}
            <Route path="/login" element={<LoginPage />} />

            {/* Application Shell Routes */}
            <Route
              path="*"
              element={
                <AppShellInner
                  rangeId={rangeId}
                  setRangeId={setRangeId}
                  overview={overview}
                  refresh={refresh}
                  replayIntro={replayIntro}
                  setEnquiryModalOpen={setEnquiryModalOpen}
                  setDesignModalOpen={setDesignModalOpen}
                  setWorkOrderModalOpen={setWorkOrderModalOpen}
                />
              }
            />
          </Routes>
        </Suspense>

        {/* Global Modals */}
        <EnquiryFormModal
          open={enquiryModalOpen}
          onClose={() => setEnquiryModalOpen(false)}
          onCreateSuccess={() => refresh()}
        />
        <DesignFormModal
          open={designModalOpen}
          onClose={() => setDesignModalOpen(false)}
          onCreateSuccess={() => refresh()}
        />
        <WorkOrderFormModal
          open={workOrderModalOpen}
          onClose={() => setWorkOrderModalOpen(false)}
          onCreateSuccess={() => refresh()}
        />
      </div>
    </BrowserRouter>
  )
}
