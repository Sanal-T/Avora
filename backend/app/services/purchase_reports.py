"""Read-only purchase reports. The same rows feed the PDF and Excel downloads."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import CondPageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

from app.services.quotation_pdf import REGULAR, BOLD, NAVY, ORANGE, BODY
from app.sync.mapper import parse_date

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def destination(row):
    return (row.get("purchase_destination") or "").strip().title() or "Unassigned"


def site(row):
    return " ".join((row.get("site_name") or "").split()) if destination(row) == "Site" else ""


def matches(row, target, name, search):
    if target != "All" and destination(row) != target:
        return False
    if name is not None and site(row).lower() != name.lower():
        return False
    return not search or any(search in (row.get(key) or "").lower() for key in (
        "reference", "document_number", "party_name", "description", "status", "purchase_destination", "site_name"))


def sort_purchases(rows, sort):
    field, direction = sort.split("-")
    key = {
        "date": lambda row: row["record_date"] or "",
        "site": lambda row: site(row).lower(),
        "supplier": lambda row: (row["party_name"] or "").strip().lower(),
    }[field]
    # Ties retain newest bills first, and empty values stay last in either direction.
    ordered = sorted(rows, key=lambda row: (row["record_date"] or "", row["id"]), reverse=True)
    populated = sorted((row for row in ordered if key(row)), key=key, reverse=direction == "desc")
    return populated + [row for row in ordered if not key(row)]


def totals(rows):
    return [sum((Decimal(str(row[key] or 0)) for row in rows), Decimal(0))
            for key in ("amount", "paid", "balance")]


def summary(rows):
    groups = {}
    for row in sort_purchases(rows, "date-desc"):
        key = (destination(row), site(row).lower())
        groups.setdefault(key, []).append(row)
    return [[kind, site(group[0]) or ("Unnamed site" if kind == "Site" else ""), len(group), *totals(group)]
            for (kind, _), group in sorted(groups.items())]


def excel_report(rows, subtitle):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    book.remove(book.active)

    def sheet(name, headers, widths, data, amounts):
        ws = book.create_sheet(name)
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = "C5"
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        last = get_column_letter(len(headers))
        amount, paid, balance = totals(rows)
        metrics = f"{len(rows)} purchases     /     Purchased  {amount:,.2f}     /     Paid  {paid:,.2f}     /     Pending  {balance:,.2f} INR"
        for i, text in enumerate(("AVORA    /    " + name.upper(), subtitle, metrics), 1):
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=len(headers))
            ws.cell(i, 1, text)
        ws.append(headers)
        for line in data:
            ws.append(line)
        end = ws.max_row
        ws.auto_filter.ref = f"A4:{last}{end}"
        ws.append(["Filtered total"])
        for col in amounts:
            letter = get_column_letter(col)
            ws.cell(end + 1, col, f"=SUBTOTAL(109,{letter}5:{letter}{end})")
        for i, cells in enumerate(ws.iter_rows(), 1):
            head = i in (1, 4)
            fill = "14283E" if head else "FFEBD9" if i == end + 1 else "F0F4F8" if i % 2 else "FFFFFF"
            ws.row_dimensions[i].height = 32 if i == 1 else 25 if i <= 4 else None
            for cell in cells:
                if 5 <= i <= end and isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.fill = PatternFill("solid", fgColor=fill)
                cell.font = Font(name="Calibri", size=15 if i == 1 else 11, bold=head or i == end + 1,
                                 color="FFFFFF" if head else "AC400A" if i == end + 1 else "23374E")
                cell.alignment = Alignment(vertical="center", wrap_text=i >= 4)
                if i >= 5 and cell.column in amounts:
                    cell.number_format = "#,##0" if name == "Summary" and cell.column == 3 else "#,##0.00"
                if isinstance(cell.value, date):
                    cell.number_format = "dd mmm yyyy"

    sheet("Summary", ["Destination", "Site name", "Purchases", "Purchased", "Paid", "Pending payables"],
          [22, 36, 15, 21, 20, 24], summary(rows), [3, 4, 5, 6])
    sheet("Purchases", ["Purchase", "Bill date", "Vendor", "Item", "Destination", "Site name", "Invoice",
                        "Due date", "Amount", "Paid", "Balance", "Status"],
          [21, 17, 32, 42, 17, 30, 20, 17, 18, 18, 18, 18],
          [[r["reference"] or f"#{r['id']}", parse_date(r["record_date"]), r["party_name"], r["description"],
            destination(r), site(r), r["document_number"], parse_date(r["due_date"]), r["amount"], r["paid"],
            r["balance"], r["status"]] for r in rows], [9, 10, 11])
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def pdf_report(rows, subtitle):
    buf = BytesIO()
    width, height = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=(width, height), leftMargin=24, rightMargin=24,
                            topMargin=42, bottomMargin=36, title="Avora purchase report")
    def page(canvas, document):
        canvas.setFillColor(ORANGE)
        canvas.setFont(BOLD, 11)
        canvas.drawString(30, height-27, "AVORA    /    PURCHASES")
        canvas.setFillColor(BODY)
        canvas.setFont(REGULAR, 9)
        canvas.drawRightString(width-30, height-27, "Accounts   /   INR")
        canvas.drawString(30, 19, "Internal use    /    Bills by date · Balances reflect payments recorded at export")
        canvas.drawRightString(width-30, 19, f"Page {document.page}")

    def p(value, bold=False, right=False, color=NAVY, size=10, **kw):
        return Paragraph(escape(str(value if value is not None else "—")).replace("\n","<br/>"),
                         ParagraphStyle("cell", fontName=BOLD if bold else REGULAR, fontSize=size,
                                        leading=size*1.32, alignment=2 if right else 0, textColor=color, **kw))

    def table(headers, data, widths, numeric):
        body = [[p(label, True, i >= numeric, "white") for i, label in enumerate(headers)]]
        for row in data:
            body.append([p(f"{v:,.2f}" if isinstance(v, Decimal) else v, i == len(row)-1, i >= numeric,
                           ORANGE if i == len(row)-1 else BODY) for i, v in enumerate(row)])
        return Table(body, colWidths=[(width-60)*x/100 for x in widths], repeatRows=1, splitInRow=1,
                     style=TableStyle([("BACKGROUND",(0,0),(-1,0),NAVY),
                        ("ROWBACKGROUNDS",(0,1),(-1,-1),["#F0F4F8","#FFFFFF"]),
                        ("VALIGN",(0,0),(-1,-1),"MIDDLE"),("TOPPADDING",(0,0),(-1,-1),7),
                        ("BOTTOMPADDING",(0,0),(-1,-1),7)]))

    story = [p(subtitle, True, size=16, spaceAfter=12),
             table(["Purchases", "Purchased", "Paid", "Pending payables"],
                   [[len(rows), *totals(rows)]], [20,26,26,28], 1),
             CondPageBreak(135), p("By destination", True, size=13, spaceBefore=14, spaceAfter=6),
             table(["Destination","Site name","Bills","Purchased","Paid","Pending"],summary(rows),[15,27,8,17,16,17],2),
             CondPageBreak(135), p("Purchase register", True, size=13, spaceBefore=14, spaceAfter=6)]
    detail = []
    for r in rows:
        detail.append([(r["reference"] or f"#{r['id']}") + "\n" + (r["record_date"] or "Undated"),
                       r["party_name"] + "\n" + (r["description"] or ""),
                       destination(r) + "\n" + site(r),
                       (r["document_number"] or "—") + "\nDue " + (r["due_date"] or "—"),
                       r["status"], *totals([r])])
    story.append(table(["Purchase / Date", "Vendor / Item", "Destination", "Invoice / Due", "Status",
                        "Amount", "Paid", "Balance"], detail, [13,19,12,12,9,12,11,12], 5))
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()
