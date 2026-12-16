"""Phone-friendly internal report, built from the authorised detail response."""
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, HRFlowable

from app.schemas.quotation import QuotationRead


def report_fonts():
    for regular, bold in [
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]:
        if Path(regular).exists() and Path(bold).exists():
            pdfmetrics.registerFont(TTFont("Avora", regular))
            pdfmetrics.registerFont(TTFont("AvoraBold", bold))
            return "Avora", "AvoraBold"
    return "Helvetica", "Helvetica-Bold"


REGULAR, BOLD = report_fonts()


def quotation_pdf(q: QuotationRead) -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A5, leftMargin=20, rightMargin=20,
                            topMargin=37, bottomMargin=35, title=f"Avora quotation {q.quotation_number}")
    story = []
    ink, muted, orange = "#152333", "#46576A", "#BA4700"

    def page(canvas, document):
        canvas.setFillColor(orange)
        canvas.setFont(BOLD, 10)
        canvas.drawString(26, A5[1] - 25, "AVORA   /   QUOTATIONS")
        canvas.setFont(REGULAR, 9)
        canvas.setFillColor(muted)
        canvas.drawRightString(A5[0] - 26, A5[1] - 25, f"#{q.quotation_number}")
        canvas.drawString(26, 18, "Internal report   /   Confidential")
        canvas.drawRightString(A5[0] - 26, 18, f"Page {document.page}")

    def line(value, size=11, color=ink, bold=False, heading=False):
        style = ParagraphStyle("line", fontName=BOLD if bold else REGULAR,
                               fontSize=size, leading=size * 1.3, textColor=color,
                               spaceBefore=9 if heading else 0, spaceAfter=4, keepWithNext=heading)
        story.append(Paragraph(escape(str(value)).replace("\n", "<br/>"), style))

    def section(title):
        line(title, 13, orange, True, True)

    def fields(row):
        parts = [
            f'<font name="{BOLD}" color="{muted}">{escape(key)}</font>  {escape(str(value))}'
            for key, value in row.items() if value is not None and value != ""
        ]
        if parts:
            story.append(Paragraph(" &nbsp;·&nbsp; ".join(parts).replace("\n", "<br/>"), field_style))

    field_style = ParagraphStyle("fields", fontName=REGULAR, fontSize=11, leading=15, textColor=ink, spaceAfter=4)

    def money(value):
        return f"{q.currency} {value:,.2f}"

    def items(rows):
        for i, item in enumerate(rows, 1):
            line(f"{i}. {item.description}", bold=True, heading=True)
            fields({"Code": item.item_code, "Qty": f"{item.quantity} {item.unit}",
                    "Rate": money(item.unit_price), "Amount": money(item.total_price)})
            story.append(Spacer(1, 4))

    line(q.project_name or q.customer_company or q.customer_name or "Quotation", 18, bold=True)
    if len(q.options) > 1:
        line(q.options[q.option_index].label + (" (saved)" if q.option_index == q.saved_option_index else " (preview)"), 13, orange, True)
    fields({"Client": q.customer_name, "Location" if q.is_read_only else "Company": q.customer_company})
    fields({"Quotation date" if q.is_read_only else "Sent": q.sent_date, "Valid until": q.valid_until,
            "Status": q.status, "Revision": q.revision_number, "Enquiry": q.enquiry_number})
    line(f"Total    {money(q.total_amount)}", 16, orange, True)
    fields({"Subtotal": money(q.subtotal), "Discount": money(q.discount_amount) if q.discount_amount else None,
            f"Tax ({q.tax_rate}%)": money(q.tax_amount)})
    fields({"Approved value": money(q.approved_value) if q.approved_value is not None else None,
            "Approved on": q.approved_at, "Rejection reason": q.rejection_reason,
            "Work order": "Created" if q.has_work_order else None,
            "Remarks": q.remarks if not q.is_read_only else None})
    line(f"Created {q.created_at:%d %b %Y %H:%M}    /    Updated {q.updated_at:%d %b %Y %H:%M}", 9, muted)
    section("Quoted items")
    if not q.items:
        line("No item breakdown recorded.")
    items(q.items)
    for group in q.sections:
        section(group.title)
        for index, row in enumerate(group.rows):
            if "Field" in row and "Value" in row:
                fields({row["Field"]: row["Value"]})
            else:
                if index:
                    story.append(HRFlowable(width="100%", color="#DFE5EC", spaceBefore=3, spaceAfter=6))
                fields(row)
    if q.follow_ups:
        section("Follow-ups")
        for entry in q.follow_ups:
            fields({"Scheduled": entry.scheduled_date, "Owner": entry.assigned_employee_name,
                    "Contact": entry.contacted_person, "Company": entry.company, "Method": entry.contact_method,
                    "Notes": entry.notes, "Response": entry.customer_response, "Outcome": entry.outcome,
                    "Next": entry.next_follow_up_date, "Completed": entry.completed_date or ("Yes" if entry.is_completed else "No")})
    for revision in q.revisions:
        section(f"Revision {revision.revision_number} / {money(revision.total_amount)}")
        fields({"Created": revision.created_at, "Changes": revision.change_summary})
        if revision.snapshot:
            items(revision.snapshot.items)
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return output.getvalue()
