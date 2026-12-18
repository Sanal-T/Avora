"""Polished A4 quotation report built from the authorised QuotationRead payload."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    CondPageBreak,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.schemas.quotation import QuotationRead


def report_fonts() -> tuple[str, str, str]:
    mono = "Courier"
    for candidate in (
        "C:/Windows/Fonts/consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ):
        if Path(candidate).exists():
            pdfmetrics.registerFont(TTFont("AvoraMono", candidate))
            mono = "AvoraMono"
            break

    for regular, bold in (
        ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ):
        if Path(regular).exists() and Path(bold).exists():
            pdfmetrics.registerFont(TTFont("Avora", regular))
            pdfmetrics.registerFont(TTFont("AvoraBold", bold))
            return "Avora", "AvoraBold", mono
    return "Helvetica", "Helvetica-Bold", mono


REGULAR, BOLD, MONO = report_fonts()

# Design palette: Deep Slate + Signal Orange on crisp white
NAVY = "#0F172A"
SLATE = "#1E293B"
BODY = "#334155"
MUTED = "#64748B"
ORANGE = "#C2410C"
ORANGE_BRIGHT = "#EA580C"
ORANGE_BG = "#FFF7ED"
ORANGE_BORDER = "#FDBA74"
SURFACE = "#F8FAFC"
SURFACE_ALT = "#F1F5F9"
BORDER = "#E2E8F0"
BORDER_STRONG = "#CBD5E1"


def _status_colors(status: str | None) -> tuple[str, str]:
    s = (status or "").strip().lower()
    if any(k in s for k in ("approv", "convert", "confirm", "won")):
        return "#166534", "#DCFCE7"
    if any(k in s for k in ("reject", "cancel", "drop", "lost")):
        return "#991B1B", "#FEE2E2"
    if any(k in s for k in ("await", "pending", "forward", "review", "sent")):
        return "#9A3412", "#FFEDD5"
    return "#334155", "#F1F5F9"


def _make_numbered_canvas(quotation_number: str, revision: int | None):
    class NumberedCanvas(canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict] = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_chrome(total_pages)
                super().showPage()
            super().save()

        def _draw_chrome(self, total_pages: int):
            w, h = A4
            margin = 34
            # Top Signal Orange accent strip
            self.setFillColor(ORANGE_BRIGHT)
            self.rect(0, h - 4, w, 4, stroke=0, fill=1)

            # Header left: Brand + document label
            self.setFillColor(NAVY)
            self.setFont(BOLD, 12.5)
            self.drawString(margin, h - 28, "AVORA")
            self.setFillColor(BORDER_STRONG)
            self.setFont(REGULAR, 11)
            self.drawString(margin + 48, h - 28, "|")
            self.setFillColor(ORANGE)
            self.setFont(BOLD, 8.5)
            self.drawString(margin + 56, h - 27.5, "QUOTATION DETAILS")

            # Header right: Quote number + revision
            self.setFillColor(NAVY)
            self.setFont(BOLD, 10.5)
            rev_text = f"  ·  Rev {revision}" if revision else ""
            self.drawRightString(w - margin, h - 27.5, f"#{quotation_number}{rev_text}")

            # Header divider
            self.setStrokeColor(BORDER)
            self.setLineWidth(0.75)
            self.line(margin, h - 38, w - margin, h - 38)

            # Footer divider + text
            self.line(margin, 32, w - margin, 32)
            self.setFillColor(MUTED)
            self.setFont(REGULAR, 8)
            self.drawString(margin, 19, "Confidential  ·  Internal Costing & Operations")
            self.drawRightString(w - margin, 19, f"Page {self._pageNumber} of {total_pages}")

    return NumberedCanvas


def quotation_pdf(q: QuotationRead) -> bytes:
    output = BytesIO()
    margin = 34
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=52,
        bottomMargin=44,
        title=f"Avora quotation {q.quotation_number}",
    )
    story = []
    width = A4[0] - (margin * 2)
    symbol = "₹" if q.currency == "INR" and REGULAR != "Helvetica" else f"{q.currency} "
    option = q.options[q.option_index].label if q.options and q.option_index is not None else ""
    preview = q.option_index != q.saved_option_index

    def para(
        value,
        size=9.5,
        bold=False,
        color=BODY,
        right=False,
        center=False,
        mono=False,
        leading_mult=1.35,
        **kw,
    ):
        font_name = MONO if mono else (BOLD if bold else REGULAR)
        align = 2 if right else (1 if center else 0)
        style = ParagraphStyle(
            "avora_p",
            fontName=font_name,
            fontSize=size,
            leading=size * leading_mult,
            textColor=color,
            alignment=align,
            **kw,
        )
        return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)

    def money(value) -> str:
        if value in (None, ""):
            return "—"
        try:
            amount = Decimal(str(value).replace(",", ""))
        except InvalidOperation:
            return str(value)
        whole, fraction = f"{abs(amount):.2f}".split(".")
        groups = [whole[-3:]]
        whole = whole[:-3]
        while whole:
            groups.insert(0, whole[-2:])
            whole = whole[:-2]
        return ("-" if amount < 0 else "") + symbol + ",".join(groups) + "." + fraction

    def parse_decimal_safe(value) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return Decimal(str(value).replace(",", ""))
        except InvalidOperation:
            return None

    def fmt_date(value) -> str:
        if value in (None, ""):
            return "—"
        try:
            dt = datetime.fromisoformat(str(value))
            return dt.strftime("%d %b %Y" if len(str(value)) == 10 else "%d %b %Y, %I:%M %p")
        except ValueError:
            return str(value)

    def section_heading(title: str, subtitle: str | None = None, badge: str | None = None):
        left = para(title, 11.5, True, NAVY)
        right = para(badge, 8.5, True, ORANGE, right=True) if badge else para("", 8.5)
        bar = Table(
            [[left, right]],
            colWidths=[width * 0.75, width * 0.25],
            style=TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LINEBEFORE", (0, 0), (0, 0), 3.0, ORANGE_BRIGHT),
                ("LEFTPADDING", (0, 0), (0, 0), 7),
                ("LEFTPADDING", (1, 0), (1, 0), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]),
        )
        bar.keepWithNext = True
        story.append(Spacer(1, 10))
        story.append(bar)
        if subtitle:
            sub = para(subtitle, 8.5, color=MUTED, spaceBefore=3, spaceAfter=4, keepWithNext=True)
            story.append(sub)
        else:
            sp = Spacer(1, 5)
            sp.keepWithNext = True
            story.append(sp)

    def card_table(rows, col_widths, *, bg=SURFACE, border_color=BORDER, pad_v=5, pad_h=9):
        if not rows:
            return None
        return Table(
            rows,
            colWidths=col_widths,
            splitInRow=1,
            style=TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("BOX", (0, 0), (-1, -1), 0.75, border_color),
                ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), pad_v),
                ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
                ("LEFTPADDING", (0, 0), (-1, -1), pad_h),
                ("RIGHTPADDING", (0, 0), (-1, -1), pad_h),
            ]),
        )

    def two_col_kv_grid(pairs, col_width=None, long_keys=("work description", "specification", "terms conditions", "notes", "changes", "rejection reason", "remarks")):
        """Format short key/value pairs into a 2-pair-per-row grid and long text full-width."""
        w_total = col_width or width
        cleaned: list[tuple[str, str]] = []
        for k, v in pairs:
            if v is None or str(v).strip() == "":
                continue
            val = v
            if k in ("Created", "Approved on", "Approved at", "Locked at", "Updated", "Sent", "Quotation date", "Valid until"):
                val = fmt_date(val)
            elif k == "Is locked":
                k = "Locked"
                val = "Yes" if str(val).lower() in ("true", "1") else "No"
            elif k in ("Rate", "Amount"):
                val = money(val)
            cleaned.append((str(k), str(val)))
        if not cleaned:
            return []

        short_pairs = [(k, v) for k, v in cleaned if k.lower() not in long_keys and len(v) <= 44]
        long_pairs = [(k, v) for k, v in cleaned if not (k.lower() not in long_keys and len(v) <= 44)]

        flowables = []
        if short_pairs:
            grid_rows = []
            half = w_total / 2.0
            for idx in range(0, len(short_pairs), 2):
                k1, v1 = short_pairs[idx]
                cell1 = [para(k1.upper(), 7.5, True, MUTED, spaceAfter=1), para(v1, 9.5, False, SLATE)]
                if idx + 1 < len(short_pairs):
                    k2, v2 = short_pairs[idx + 1]
                    cell2 = [para(k2.upper(), 7.5, True, MUTED, spaceAfter=1), para(v2, 9.5, False, SLATE)]
                else:
                    cell2 = ""
                grid_rows.append([cell1, cell2])
            t = Table(
                grid_rows,
                colWidths=[half, half],
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                    ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                    ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 9),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ]),
            )
            flowables.append(t)
        if long_pairs:
            long_rows = [
                [[para(k.upper(), 7.5, True, MUTED, spaceAfter=2), para(v, 9.5, False, SLATE)]]
                for k, v in long_pairs
            ]
            t_long = Table(
                long_rows,
                colWidths=[w_total],
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BACKGROUND", (0, 0), (-1, -1), "#FFFFFF"),
                    ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                    ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 9),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ]),
            )
            if short_pairs:
                flowables.append(Spacer(1, 5))
            flowables.append(t_long)
        return flowables

    def build_cost_table(pairs):
        values = dict(pairs)
        rows = []
        highlight_indices = []
        total_indices = []
        for key, value in pairs:
            if value is None or value == "":
                continue
            if key.endswith(" percent"):
                if key[:-8] + " amount" in values:
                    continue
                display_key, display_val = key[:-8] + " rate", f"{value}%"
            else:
                if key.endswith(" amount") and key[:-7] + " percent" in values:
                    display_key = f"{key[:-7]} ({values[key[:-7] + ' percent']}%)"
                else:
                    display_key = key
                display_val = money(value)
            lower = display_key.lower()
            is_grand = any(tok in lower for tok in ("pre tax total", "total frame section", "grand total"))
            is_sub = lower in ("subtotal",)
            idx = len(rows)
            if is_grand:
                total_indices.append(idx)
            elif is_sub:
                highlight_indices.append(idx)
            rows.append([
                para(display_key, 9.5, is_grand or is_sub, NAVY if is_grand else (SLATE if is_sub else BODY)),
                para(display_val, 9.5, is_grand or is_sub, ORANGE if is_grand else NAVY, right=True),
            ])
        if not rows:
            return
        rules = [
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("ROWBACKGROUNDS", (0, 0), (-1, -1), [SURFACE, "#FFFFFF"]),
            ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 5.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ]
        for idx in highlight_indices:
            rules.append(("BACKGROUND", (0, idx), (-1, idx), SURFACE_ALT))
            rules.append(("LINEABOVE", (0, idx), (-1, idx), 0.75, BORDER_STRONG))
        for idx in total_indices:
            rules.append(("BACKGROUND", (0, idx), (-1, idx), ORANGE_BG))
            rules.append(("LINEABOVE", (0, idx), (-1, idx), 0.9, ORANGE_BORDER))
        story.append(Table(rows, colWidths=[width * 0.65, width * 0.35], splitInRow=1, style=TableStyle(rules)))

    def build_items_table(title: str, entries, *, totals_rows=None, show_section_total=False):
        if title:
            badge = f"{len(entries)} item{'s' if len(entries) != 1 else ''}" if entries else None
            section_heading(title, badge=badge)
        if not entries:
            story.append(para("No item breakdown recorded.", 9.5, color=MUTED, spaceAfter=6))
            return

        rows = [[
            para("ITEM & SPECIFICATION", 8, True, "#FFFFFF"),
            para("QTY", 8, True, "#FFFFFF", right=True),
            para("RATE", 8, True, "#FFFFFF", right=True),
            para("AMOUNT", 8, True, "#FFFFFF", right=True),
        ]]
        running_total = Decimal("0.00")
        has_numeric_total = True
        for name, detail, qty, rate, amount in entries:
            cell = [para(name, 9.5, True, NAVY)]
            if detail:
                cell.append(para(detail, 8.5, color=MUTED, spaceBefore=1.5))
            rows.append([
                cell,
                para(qty or "—", 9, color=SLATE, right=True),
                para(money(rate), 9, color=SLATE, right=True),
                para(money(amount), 9.5, True, NAVY, right=True),
            ])
            amt_dec = parse_decimal_safe(amount)
            if amt_dec is not None:
                running_total += amt_dec
            else:
                has_numeric_total = False

        body_end = len(rows) - 1
        rules = [
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("VALIGN", (0, 1), (0, body_end), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, body_end), ["#FFFFFF", SURFACE]),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER),
            ("TOPPADDING", (0, 0), (-1, 0), 7),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
            ("TOPPADDING", (0, 1), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 1), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ]

        if totals_rows:
            for idx, (label, val, is_grand) in enumerate(totals_rows):
                row_idx = len(rows)
                rows.append([
                    "",
                    "",
                    para(label, 9.5, is_grand, NAVY if is_grand else MUTED, right=True),
                    para(money(val), 10.5 if is_grand else 9.5, True, ORANGE if is_grand else NAVY, right=True),
                ])
                if idx == 0:
                    rules.append(("LINEABOVE", (0, row_idx), (-1, row_idx), 0.9, BORDER_STRONG))
                if is_grand:
                    rules.append(("BACKGROUND", (0, row_idx), (-1, row_idx), ORANGE_BG))
                    rules.append(("LINEABOVE", (0, row_idx), (-1, row_idx), 1.0, ORANGE_BORDER))
                else:
                    rules.append(("BACKGROUND", (0, row_idx), (-1, row_idx), SURFACE))
        elif show_section_total and has_numeric_total and len(entries) >= 2:
            row_idx = len(rows)
            rows.append([
                "",
                "",
                para("Section total", 9, True, MUTED, right=True),
                para(money(running_total), 9.5, True, NAVY, right=True),
            ])
            rules.append(("BACKGROUND", (0, row_idx), (-1, row_idx), SURFACE_ALT))
            rules.append(("LINEABOVE", (0, row_idx), (-1, row_idx), 0.8, BORDER_STRONG))

        story.append(
            Table(
                rows,
                colWidths=[width * 0.46, width * 0.14, width * 0.19, width * 0.21],
                repeatRows=1,
                splitInRow=1,
                style=TableStyle(rules),
            )
        )

    # --- PAGE 1: EXECUTIVE HEADER & SUMMARY ---
    project_title = q.project_name or q.customer_company or q.customer_name or f"Quotation #{q.quotation_number}"
    status_fg, status_bg = _status_colors(q.status)
    option_label = (option + (" · Preview" if preview else " · Saved")) if option else "Quoted Total"

    title_cell = para(project_title, 17, True, NAVY, leading_mult=1.2)
    status_pill = Table(
        [[para(q.status or "Draft", 8.5, True, status_fg, center=True)]],
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), status_bg),
            ("BOX", (0, 0), (-1, -1), 0.6, status_fg),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]),
    )
    story.append(
        Table(
            [[title_cell, status_pill]],
            colWidths=[width * 0.74, width * 0.26],
            style=TableStyle([
                ("VALIGN", (0, 0), (0, 0), "MIDDLE"),
                ("VALIGN", (1, 0), (1, 0), "MIDDLE"),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]),
        )
    )

    # Two-column top summary: Client details card (left) + Commercial Summary card (right)
    left_w = width * 0.54
    gap_w = width * 0.03
    right_w = width * 0.43

    meta_pairs = [
        ("Client", q.customer_name),
        ("Location" if q.is_read_only else "Company", q.customer_company),
        ("Quotation Date" if q.is_read_only else "Sent", fmt_date(q.sent_date) if q.sent_date else None),
        ("Valid Until", fmt_date(q.valid_until) if q.valid_until else None),
        ("Revision", q.revision_number),
        ("Enquiry Ref", q.enquiry_number),
    ]
    left_rows = [
        [para("CLIENT & REFERENCE", 8, True, NAVY)],
        *[
            [
                Table(
                    [[para(k, 8.5, color=MUTED), para(str(v), 9, True, SLATE, right=True)]],
                    colWidths=[left_w * 0.38 - 9, left_w * 0.62 - 9],
                    style=TableStyle([
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ]),
                )
            ]
            for k, v in meta_pairs
            if v is not None and v != ""
        ],
    ]
    left_card = Table(
        left_rows,
        colWidths=[left_w],
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), SURFACE_ALT),
            ("BACKGROUND", (0, 1), (-1, -1), SURFACE),
            ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
            ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ]),
    )

    commercial_rows = [
        [para(option_label.upper(), 8, True, ORANGE)],
        [para(money(q.total_amount), 19, True, ORANGE, leading_mult=1.15)],
        [
            Table(
                [
                    [para("Subtotal", 8.5, color=MUTED), para(money(q.subtotal), 9, False, SLATE, right=True)],
                    *(
                        [[para("Discount", 8.5, color=MUTED), para(f"-{money(q.discount_amount)}", 9, False, SLATE, right=True)]]
                        if q.discount_amount
                        else []
                    ),
                    [para(f"Tax ({q.tax_rate}%)", 8.5, color=MUTED), para(money(q.tax_amount), 9, False, SLATE, right=True)],
                ],
                colWidths=[right_w * 0.48 - 10, right_w * 0.52 - 10],
                style=TableStyle([
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]),
            )
        ],
    ]
    if q.approved_value is not None and q.approved_value != q.total_amount:
        commercial_rows.append([
            Table(
                [[para("Approved Value", 8.5, True, "#166534"), para(money(q.approved_value), 9, True, "#166534", right=True)]],
                colWidths=[right_w * 0.5 - 10, right_w * 0.5 - 10],
                style=TableStyle([
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]),
            )
        ])

    right_card = Table(
        commercial_rows,
        colWidths=[right_w],
        style=TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), ORANGE_BG),
            ("BOX", (0, 0), (-1, -1), 0.9, ORANGE_BORDER),
            ("LINEABOVE", (0, 0), (-1, 0), 2.5, ORANGE_BRIGHT),
            ("LINEBELOW", (0, 1), (-1, 1), 0.6, ORANGE_BORDER),
            ("TOPPADDING", (0, 0), (-1, 0), 6),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
            ("TOPPADDING", (0, 1), (-1, 1), 2),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 7),
            ("TOPPADDING", (0, 2), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 2), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ]),
    )

    story.append(
        Table(
            [[left_card, "", right_card]],
            colWidths=[left_w, gap_w, right_w],
            style=TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]),
        )
    )

    # Quoted items table with integrated totals footer
    totals_footer = [("Subtotal", q.subtotal, False)]
    if q.discount_amount:
        totals_footer.append(("Discount", -q.discount_amount, False))
    totals_footer.append((f"Tax ({q.tax_rate}%)", q.tax_amount, False))
    totals_footer.append(("Grand total", q.total_amount, True))

    quoted_entries = [
        (i.description, i.item_code, f"{i.quantity} {i.unit}", i.unit_price, i.total_price)
        for i in q.items
    ]
    build_items_table("Quoted Items", quoted_entries, totals_rows=totals_footer)

    extra_notes = [
        ("Work order", "Created" if q.has_work_order else None),
        ("Rejection reason", q.rejection_reason),
        ("Remarks", q.remarks if not q.is_read_only else None),
    ]
    extra_flow = two_col_kv_grid(extra_notes)
    if extra_flow:
        story.append(Spacer(1, 6))
        story.extend(extra_flow)

    # --- ADDITIONAL SECTIONS ---
    history = []
    workflow_rows = None
    for group in q.sections:
        title = group.title
        if title == "Quotation options (INR)":
            opt_notes = [
                ("Option details", row["Description"])
                for row in group.rows
                if row.get("Description")
            ]
            if opt_notes:
                story.append(Spacer(1, 6))
                story.extend(two_col_kv_grid(opt_notes))
            continue
        if title == "Activity history":
            history = group.rows
            continue
        if title == "Workflow and approval":
            workflow_rows = group.rows
            continue

        if title.endswith((" / Materials", " / Expenses", " / Frame")) or title in ("Materials", "Expenses", "Frame"):
            entries = []
            for row in group.rows:
                qty = row.get("Qty") or row.get("Quantity") or row.get("Sqft") or ""
                detail = [row.get("Description"), row.get("Size")]
                if row.get("Width") or row.get("Height"):
                    detail.append(f"{row.get('Width', '—')} × {row.get('Height', '—')} {row.get('Dim unit', '')}".strip())
                if row.get("Sqft") and (row.get("Quantity") or row.get("Qty")):
                    detail.append(row["Sqft"] + " sq ft")
                entries.append((
                    row.get("Name") or "Item",
                    " · ".join(v for v in detail if v and v != "-"),
                    f"{qty} {row.get('Unit', '')}".strip(),
                    row.get("Rate"),
                    row.get("Total") or row.get("Amount"),
                ))
            story.append(CondPageBreak(min(220, 60 + len(entries) * 26)))
            build_items_table(title, entries, show_section_total=True)
            continue

        if title.endswith("Cost breakdown (INR)"):
            pairs = [(row["Field"], row["Value"]) for row in group.rows if "Field" in row]
            keys = {k for k, _ in pairs}
            count = sum(not (k.endswith(" percent") and k[:-8] + " amount" in keys) for k in keys)
            story.append(CondPageBreak(min(260, 45 + count * 20)))
            section_heading(title)
            build_cost_table(pairs)
            continue

        if title.startswith("Images"):
            story.append(CondPageBreak(120))
            section_heading(title, badge=f"{len(group.rows)} file{'s' if len(group.rows) != 1 else ''}")
            img_rows = [[para("VIEW", 8, True, "#FFFFFF"), para("IMAGE PATH", 8, True, "#FFFFFF")]]
            for row in group.rows:
                img_rows.append([
                    para(row.get("View") or "—", 9, True, SLATE),
                    para(row.get("Image") or "—", 8.5, color=BODY, mono=True),
                ])
            story.append(
                Table(
                    img_rows,
                    colWidths=[width * 0.36, width * 0.64],
                    repeatRows=1,
                    splitInRow=1,
                    style=TableStyle([
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), ["#FFFFFF", SURFACE]),
                        ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                        ("LINEBELOW", (0, 0), (-1, -2), 0.4, BORDER),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ("LEFTPADDING", (0, 0), (-1, -1), 9),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                    ]),
                )
            )
            continue

        story.append(CondPageBreak(150))
        section_heading(title)
        if all("Field" in row for row in group.rows):
            story.extend(two_col_kv_grid([(row["Field"], row["Value"]) for row in group.rows]))
        else:
            for row in group.rows:
                story.extend(two_col_kv_grid(row.items()))

    # --- WORKFLOW & RECORD DATES (side-by-side when both exist) ---
    date_pairs = [
        ("Created", fmt_date(q.created_at) if q.created_at else None),
        ("Updated", fmt_date(q.updated_at) if q.updated_at else None),
        ("Approved on", fmt_date(q.approved_at) if q.approved_at else None),
    ]
    date_pairs = [(k, v) for k, v in date_pairs if v and v != "—"]

    if workflow_rows and date_pairs:
        story.append(CondPageBreak(140))
        half_w = (width - 14) / 2.0
        wf_pairs = [
            (
                "Locked" if row["Field"] == "Is locked" else row["Field"],
                ("Yes" if str(row["Value"]).lower() in ("true", "1") else "No") if row["Field"] == "Is locked" else row["Value"],
            )
            for row in workflow_rows
            if "Field" in row
        ]
        wf_card_rows = [[para("WORKFLOW & APPROVAL", 8.5, True, NAVY)]] + [
            [
                Table(
                    [[
                        para(k, 8.5, color=MUTED),
                        para(
                            fmt_date(v) if "at" in k.lower() else str(v),
                            9, True, SLATE, right=True,
                        ),
                    ]],
                    colWidths=[half_w * 0.42 - 9, half_w * 0.58 - 9],
                    style=TableStyle([
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ]),
                )
            ]
            for k, v in wf_pairs
        ]
        dt_card_rows = [[para("RECORD DATES", 8.5, True, NAVY)]] + [
            [
                Table(
                    [[para(k, 8.5, color=MUTED), para(str(v), 9, True, SLATE, right=True)]],
                    colWidths=[half_w * 0.36 - 9, half_w * 0.64 - 9],
                    style=TableStyle([
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ]),
                )
            ]
            for k, v in date_pairs
        ]
        wf_card = card_table(wf_card_rows, [half_w])
        dt_card = card_table(dt_card_rows, [half_w])
        # Style header row of both mini cards
        for tbl in (wf_card, dt_card):
            tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), SURFACE_ALT)]))
        story.append(Spacer(1, 10))
        story.append(
            Table(
                [[wf_card, "", dt_card]],
                colWidths=[half_w, 14, half_w],
                style=TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]),
            )
        )
    else:
        if workflow_rows:
            story.append(CondPageBreak(110))
            section_heading("Workflow & Approval")
            story.extend(two_col_kv_grid([(row["Field"], row["Value"]) for row in workflow_rows if "Field" in row]))
        if date_pairs:
            story.append(CondPageBreak(100))
            section_heading("Record Dates")
            story.extend(two_col_kv_grid(date_pairs))

    # --- ACTIVITY HISTORY ---
    if history:
        story.append(CondPageBreak(130))
        section_heading("Activity History", badge=f"{len(history)} event{'s' if len(history) != 1 else ''}")
        for idx, row in enumerate(history):
            action = row.get("Action type", "Update").replace("_", " ").title()
            meta = "  ·  ".join(
                str(x)
                for x in (fmt_date(row.get("Created at")), row.get("User name"), row.get("User designation"))
                if x and x != "—"
            )
            summary = row.get("Action summary") or row.get("Value", "")
            entry = Table(
                [[[
                    para(action, 9, True, ORANGE),
                    para(meta, 8, color=MUTED, spaceBefore=1, spaceAfter=2),
                    para(summary, 9.5, False, SLATE),
                ]]],
                colWidths=[width],
                style=TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), SURFACE if idx % 2 == 0 else "#FFFFFF"),
                    ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, ORANGE_BRIGHT),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ]),
            )
            story.append(KeepTogether([entry, Spacer(1, 4)]))

    # --- FOLLOW-UPS & REVISIONS (Native Avora quotations) ---
    for entry in q.follow_ups:
        story.append(CondPageBreak(110))
        section_heading("Follow-Up")
        story.extend(
            two_col_kv_grid([
                ("Scheduled", fmt_date(entry.scheduled_date) if entry.scheduled_date else None),
                ("Owner", entry.assigned_employee_name),
                ("Contact", entry.contacted_person),
                ("Company", entry.company),
                ("Method", entry.contact_method),
                ("Response", entry.customer_response),
                ("Outcome", entry.outcome),
                ("Next", fmt_date(entry.next_follow_up_date) if entry.next_follow_up_date else None),
                ("Completed", entry.completed_date or ("Yes" if entry.is_completed else "No")),
                ("Notes", entry.notes),
            ])
        )

    for revision in q.revisions:
        story.append(CondPageBreak(130))
        section_heading(f"Revision {revision.revision_number}", badge=money(revision.total_amount))
        story.extend(
            two_col_kv_grid([
                ("Created", fmt_date(revision.created_at) if revision.created_at else None),
                ("Changes", revision.change_summary),
            ])
        )
        if revision.snapshot:
            story.append(Spacer(1, 5))
            build_items_table(
                "Archived Items",
                [
                    (i.description, i.item_code, f"{i.quantity} {i.unit}", i.unit_price, i.total_price)
                    for i in revision.snapshot.items
                ],
            )

    doc.build(story, canvasmaker=_make_numbered_canvas(q.quotation_number, q.revision_number))
    return output.getvalue()
