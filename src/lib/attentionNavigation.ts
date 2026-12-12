import type { ApiActionItem } from '../data/dashboardApi'

export function getAttentionRecordPath(item: ApiActionItem): string {
  const ref = (item.reference || '').trim()
  switch (item.department_id) {
    case 'enquiries':
      return ref ? `/enquiries?search=${encodeURIComponent(ref)}` : '/enquiries'
    case 'designs':
      return ref ? `/designs?search=${encodeURIComponent(ref)}` : '/designs'
    case 'quotations':
      if (item.key.startsWith('handoff:')) {
        return '/quotations?tab=sent_to_production'
      }
      return ref ? `/quotations?search=${encodeURIComponent(ref.split(' / ')[0])}` : '/quotations'
    case 'production':
      if (item.key.startsWith('job:') || item.key.startsWith('slot:')) {
        return '/production?tab=calendar'
      }
      return ref ? `/production?search=${encodeURIComponent(ref)}` : '/production'
    case 'accounts': {
      const ledger = item.key.startsWith('purchases:') ? 'purchases' : 'work-confirmed'
      return ref ? `/accounts?ledger=${ledger}&search=${encodeURIComponent(ref)}` : `/accounts?ledger=${ledger}`
    }
    case 'feedback':
      if (item.key.startsWith('feedback:')) {
        return `/feedback/${item.key.slice('feedback:'.length)}`
      }
      return ref ? `/feedback?search=${encodeURIComponent(ref)}` : '/feedback'
    default:
      return `/${item.department_id}`
  }
}

const istFormatter = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata',
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: true,
})

export function formatIstDueDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return `${istFormatter.format(date)} IST`
}

function formatDurationMs(ms: number): string {
  const totalMinutes = Math.max(1, Math.floor(Math.abs(ms) / 60_000))
  const days = Math.floor(totalMinutes / (60 * 24))
  const hours = Math.floor((totalMinutes % (60 * 24)) / 60)
  const mins = totalMinutes % 60
  if (days >= 1) {
    return hours > 0 ? `${days}d ${hours}h` : `${days}d`
  }
  if (hours >= 1) {
    return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`
  }
  return `${mins}m`
}

export function formatOverdueDuration(item: ApiActionItem, nowMs = Date.now()): string {
  if (item.due) {
    const dueMs = new Date(item.due).getTime()
    if (!Number.isNaN(dueMs)) {
      const diff = nowMs - dueMs
      if (diff > 0) return `${formatDurationMs(diff)} overdue`
      return `Due in ${formatDurationMs(diff)}`
    }
  }
  if (item.opened) {
    const openedMs = new Date(item.opened).getTime()
    if (!Number.isNaN(openedMs)) {
      const diff = Math.max(0, nowMs - openedMs)
      return `Open ${formatDurationMs(diff)}`
    }
  }
  return 'Immediate'
}
