import type { Quotation, QuotationItemRead } from '../../../lib/api'
import { Card } from '../../../components/ui/Card'

function imageLink(path: string) {
  const origin = import.meta.env.VITE_QUOTATION_URL || `http://${window.location.hostname}:7500`
  return <a className="text-primary hover:underline" href={new URL(path, origin).href} target="_blank" rel="noopener noreferrer">{path.slice(9)}</a>
}

function Section({ title, rows }: { title: string; rows: Record<string, string>[] }) {
  if (!rows.length) return null
  const columns = [...new Set(rows.flatMap(row => Object.keys(row)))]
  return (
    <section>
      <Card className="overflow-hidden">
        <h2 className="px-5 py-4 text-sm font-semibold">{title}</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs tabular-nums">
            <thead className="bg-muted/40 text-muted-foreground"><tr>
              {columns.map(key => <th key={key} className="whitespace-nowrap px-5 py-3">{key}</th>)}
            </tr></thead>
            <tbody>{rows.map((row, i) => (
              <tr key={i} className="border-t border-border">
                {columns.map(key => <td key={key} className="whitespace-pre-wrap px-5 py-3 align-top first:font-medium">
                  {key === 'Image' && row[key]?.startsWith('/uploads/') ? imageLink(row[key]) : row[key] || '—'}
                </td>)}
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
    </section>
  )
}

export function QuotationReport({ quote: q }: { quote: Quotation }) {
  const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: q.currency })
  const money = (value: number | string) => currency.format(Number(value))
  const lines = (items: QuotationItemRead[]) => items.map(item => ({
    ...(item.item_code ? { Code: item.item_code } : {}), Description: item.description, Qty: String(item.quantity),
    Unit: item.unit, Rate: money(item.unit_price), Amount: money(item.total_price),
  }))
  const preview = q.option_index != null && q.option_index !== q.saved_option_index
  const summary = [
    ['Client', q.customer_name], [q.is_read_only ? 'Location' : 'Company', q.customer_company],
    [q.is_read_only ? 'Quotation date' : 'Sent', q.sent_date], ['Valid until', q.valid_until],
    ['Enquiry', q.enquiry_number], ['Revision', q.revision_number], ['Quotation status', q.status],
    ['Subtotal', money(q.subtotal)], ['Discount', Number(q.discount_amount) ? money(q.discount_amount) : null],
    [`Tax (${Number(q.tax_rate)}%)`, money(q.tax_amount)],
    ['Approved value', q.approved_value != null ? money(q.approved_value) : null],
    ['Approved on', q.approved_at], ['Rejection reason', q.rejection_reason],
    ['Created', q.created_at], ['Updated', q.updated_at],
    ['Work order', q.has_work_order ? 'Created' : null], ['Remarks', !q.is_read_only && q.remarks],
  ]
  return (
    <>
      <header className="flex flex-wrap items-center justify-between gap-4 border-b pb-5">
        <div>
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Avora · Internal quotation report</p>
          <h1 className="text-2xl font-bold">#{q.quotation_number} · {q.project_name || q.customer_company || q.customer_name}</h1>
          <p className="mt-1 text-sm">{q.customer_name} · {preview ? 'Option preview' : q.status}</p>
        </div>
        <div className="text-right">
          <p className="text-xs text-muted-foreground">{preview ? 'Option preview' : 'Total quoted value'}</p>
          <strong className="text-3xl text-primary">{money(q.total_amount)}</strong>
        </div>
      </header>
      <dl className="grid gap-5 rounded-xl border bg-card p-5 sm:grid-cols-3 lg:grid-cols-4">
        {summary.map(([key, value]) => value != null && value !== false && value !== '' && (
          <div key={String(key)}>
            <dt className="text-xs text-muted-foreground">{key}</dt>
            <dd className="mt-1 break-words text-sm font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {q.items?.length ? <Section title="Quoted items" rows={lines(q.items)} /> :
        <p className="text-sm text-muted-foreground">No item breakdown recorded.</p>}
      {q.sections?.map((section, i) => <Section key={i} {...section} />)}
      <Section title="Follow-ups" rows={(q.follow_ups || []).map(f => ({
        Scheduled: f.scheduled_date, Owner: f.assigned_employee_name || '', Contact: f.contacted_person || '',
        Company: f.company || '', Method: f.contact_method || '', Notes: f.notes, Response: f.customer_response || '',
        Outcome: f.outcome || '', Next: f.next_follow_up_date || '', Completed: f.completed_date || (f.is_completed ? 'Yes' : 'No'),
      }))} />
      {q.revisions?.map(r => (
        <section key={r.id}>
          <h2 className="font-semibold">Revision {r.revision_number} · {money(r.total_amount)}</h2>
          <p className="mb-3 text-sm">{r.created_at} · {r.change_summary}</p>
          {r.snapshot && <Section title="Archived items" rows={lines(r.snapshot.items)} />}
        </section>
      ))}
    </>
  )
}
