import { useEffect, useState } from 'react'
import { Dialog } from '../../../components/ui/Dialog'
import { Input } from '../../../components/ui/Input'
import { Select } from '../../../components/ui/Select'
import { Button } from '../../../components/ui/Button'
import { toast } from '../../../lib/toast'
import type { MockDesign } from '../../../data/mockData'
import { designApi, enquiryApi } from '../../../lib/api'

export function DesignFormModal({
  open,
  onClose,
  onCreateSuccess,
}: {
  open: boolean
  onClose: () => void
  onCreateSuccess: (design: MockDesign) => void
}) {
  const [title, setTitle] = useState('')
  const [client, setClient] = useState('')
  const [enquiryCode, setEnquiryCode] = useState('')
  const [designer, setDesigner] = useState('')
  const [dueDate, setDueDate] = useState('')
  const [designers, setDesigners] = useState<{ id: string; name: string }[]>([])
  useEffect(() => {
    if (!open) return
    let active = true
    designApi.listDesigners()
      .then((items) => { if (active) setDesigners(items) })
      .catch(() => { if (active) toast.error('Could not load designers', 'Try reopening this form.') })
    return () => { active = false }
  }, [open])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!title.trim()) {
      setError('Design project title is required')
      return
    }

    setLoading(true)
    try {
      // 1. Resolve linked enquiry if available
      let enquiryId: string | null = null
      if (enquiryCode.trim()) {
        const reference = enquiryCode.trim().toUpperCase()
        const enquiryResponse = await enquiryApi.list({ search: reference })
        const enquiry = enquiryResponse.items.find((item) => item.enquiry_number.toUpperCase() === reference)
        if (!enquiry) throw new Error('Enter an exact enquiry number.')
        if (!enquiry.is_read_only) enquiryId = enquiry.id
      }

      // 2. Create design in PostgreSQL
      const created = await designApi.createDesign({
        title: title.trim(),
        description: [client.trim() && `Client: ${client.trim()}`, !enquiryId && enquiryCode.trim() && `Enquiry: ${enquiryCode.trim()}`].filter(Boolean).join('. ') || undefined,
        assigned_designer_id: designer || null,
        priority: 'Medium',
        enquiry_id: enquiryId,
        expected_completion_date: dueDate || null,
      })

      const newDesign: MockDesign = {
        id: created.id,
        code: created.design_number,
        title: created.title,
        client,
        enquiryCode: created.enquiry_number || enquiryCode,
        designer: created.assigned_designer_name || "Unassigned",
        version: 'v1.0',
        status: 'pending',
        dueDate: created.expected_completion_date || dueDate,
        completionRate: 0,
        filesCount: 1,
      }

      onCreateSuccess(newDesign)
      toast.success('Design saved', `${newDesign.code} · ${newDesign.designer}`)
      onClose()
      setTitle('')
    } catch (err: any) {
      toast.error('Failed to create design', err?.message || 'Server error occurred')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Create Design Assignment"
      description="Initialize drafting work order, CAD models and client aesthetic proposals."
      maxWidth="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <Input
          label="Project / CAD Title"
          placeholder="e.g. Executive Lounge Custom Millwork & 3D Renderings"
          required
          value={title}
          onChange={(e) => {
            setTitle(e.target.value)
            setError('')
          }}
          error={error}
        />

        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            label="Client Name"
            value={client}
            onChange={(e) => setClient(e.target.value)}
            required
          />
          <Input
            label="Enquiry Reference Code"
            value={enquiryCode}
            onChange={(e) => setEnquiryCode(e.target.value)}
            required
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Select
            label="Lead Designer"
            value={designer}
            onChange={(e) => setDesigner(e.target.value)}
            options={[{ value: '', label: 'Unassigned' }, ...designers.map((item) => ({ value: item.id, label: item.name }))]}
          />
          <Input
            label="Target Delivery Date"
            type="date"
            value={dueDate}
            onChange={(e) => setDueDate(e.target.value)}
            required
          />
        </div>

        <div className="mt-6 flex items-center justify-end gap-2 border-t border-border pt-4">
          <Button variant="outline" size="sm" type="button" onClick={onClose} disabled={loading}>
            Cancel
          </Button>
          <Button variant="primary" size="sm" type="submit" disabled={loading}>
            {loading ? 'Assigning…' : 'Create Assignment'}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
