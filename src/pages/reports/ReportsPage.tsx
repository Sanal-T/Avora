import { useLiveRefresh } from '../../lib/hooks'
import { useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import { PageContainer, PageHeader } from '../../components/shared/PageHeader'
import { Card } from '../../components/ui/Card'
import { Button } from '../../components/ui/Button'
import { apiFetch, reportsApi } from '../../lib/api'
import { toast } from '../../lib/toast'
import { getCachedData, setCachedData } from '../../lib/cache'
import { rangeDates } from '../../lib/dates'
import type { RangeKey } from '../../data/dashboard'

export function ReportsPage({ rangeId }: { rangeId: RangeKey }) {
  const { dateFrom, dateTo } = rangeDates(rangeId)
  const params = new URLSearchParams()
  if (dateFrom) params.set('date_from', dateFrom)
  if (dateTo) params.set('date_to', dateTo)
  const query = params.toString()
  const cacheKey = `reports:summary:${query}`
  const [revision, setRevision] = useState(0)
  useLiveRefresh(() => setRevision(value => value + 1))
  const [summary, setSummary] = useState<unknown>(() => getCachedData(cacheKey))
  const [loading, setLoading] = useState(() => !getCachedData(cacheKey))

  useEffect(() => {
    let active = true
    const cached = getCachedData(cacheKey)
    setSummary(cached)
    setLoading(!cached)
    reportsApi
      .getSummary(dateFrom, dateTo)
      .then((res) => {
        if (!active) return
        setCachedData(cacheKey, res)
        setSummary(res)
      })
      .catch((error) => {
        if (active) toast.error('Reports unavailable', error instanceof Error ? error.message : 'Try again.')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [cacheKey, dateFrom, dateTo, revision])

  const downloadCsv = async (endpoint: string) => {
    try {
      const csv = await apiFetch<string>(`/api/reports/${endpoint}/export?${query}`)
      const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
      const link = document.createElement('a')
      link.href = url
      link.download = `${endpoint}_report.csv`
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      toast.error('Export failed', error instanceof Error ? error.message : 'Try again.')
    }
  }

  return (
    <PageContainer>
      <PageHeader
        title="Reports & Analytics"
        description="Live database analytics and CSV exports across all business stages."
      />

      <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-4 mb-6">
        {['enquiries', 'quotations', 'projects', 'production', 'accounts'].map((mod) => (
          <Card key={mod} className="p-4 flex flex-col justify-between gap-3">
            <div className="font-medium text-sm capitalize">{mod} Report</div>
            <Button variant="outline" size="sm" onClick={() => downloadCsv(mod)}>
              <Download className="h-4 w-4 mr-1.5" />
              Export CSV
            </Button>
          </Card>
        ))}
      </div>

      {loading ? (
        <Card className="p-6 text-sm text-muted-foreground">Loading live summary...</Card>
      ) : summary ? (
        <Card className="p-5">
          <h3 className="font-semibold text-sm mb-3">Live Summary Snapshot</h3>
          <pre className="text-xs bg-muted/40 p-3 rounded overflow-x-auto">{JSON.stringify(summary, null, 2)}</pre>
        </Card>
      ) : null}
    </PageContainer>
  )
}
