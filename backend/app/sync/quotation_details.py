"""Allowlisted detail tables for one Quotation Software record."""
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from fastapi import HTTPException
from app.sync.mapper import SOURCE_QUOTATIONS, parse_json_value, parse_decimal
from app.sync.source_readers import source_engine


def records(value):
    value = parse_json_value(value)
    if isinstance(value, dict):
        value = list(value.values())
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def fields(row, keys):
    return {
        key.replace("_", " ").capitalize(): str(row[key])
        for key in keys.split()
        if row.get(key) is not None and not isinstance(row[key], (list, dict)) and str(row[key]).strip()
    }


def option_view(data, requested):
    """Project a single alternative without borrowing the saved option's costs or images."""
    options = records(data.get("options"))
    saved = data.get("active_option_index") or 0
    if saved not in range(len(options)):
        saved = 0
    index = saved if requested is None else requested
    if requested is not None and index not in range(len(options)):
        raise HTTPException(404, "Quotation option not found")
    if not options:
        return data, {}
    choices = [
        {"label": opt.get("title") or opt.get("name") or opt.get("option_key") or f"Option {i + 1}",
         "total": parse_decimal(opt.get("grand_total"))}
        for i, opt in enumerate(options)
    ]
    view = dict(data, options=[dict(options[index], title=choices[index]["label"])], active_option_index=0)
    if index != saved:
        for key in ("products", "quotation_line_items", "material_items", "expenses", "frame_items",
                    "images", "frame_images", "mockup_image", "specification", "work_description",
                    "designer_name", "estimator_name", "subtotal", "expenses_total", "material_total",
                    "profit_percent", "profit_amount", "frame_total", "pre_tax_total"):
            view[key] = options[index].get(key)
    return view, {"options": choices, "option_index": index, "saved_option_index": saved}


def quotation_sections(data, internal):
    sections = []
    images = {}

    def collect_images(label, value):
        value = parse_json_value(value)
        if isinstance(value, dict):
            for key, child in value.items():
                collect_images(f"{label} / {key.replace('_', ' ')}", child)
        elif isinstance(value, list):
            for child in value:
                collect_images(label, child)
        elif isinstance(value, str) and re.fullmatch(r"/uploads/[\w.-]+\.(?:png|jpe?g|webp|gif)", value, re.I):
            images.setdefault(value, label)

    def add(title, rows):
        rows = [row for row in rows if row]
        if rows:
            sections.append({"title": title, "rows": rows})

    def details(title, values):
        add(title, [{"Field": key, "Value": value} for key, value in values.items()])

    def costing(prefix, product):
        details(prefix + "Cost breakdown (INR)", fields(product,
            "material_total expenses_total frame_total subtotal design_transport_percent design_transport_amount "
            "service_charge_percent service_charge_amount profit_percent profit_amount pre_tax_total "
            "frame_margin_percent frame_margin_amount frame_tax_percent frame_tax_amount total_frame_section"))
        for key, title in (("material_items", "Materials"), ("frame_items", "Frame"), ("expenses", "Expenses")):
            add(prefix + title, [fields(item, "name description size width height dim_unit sqft qty quantity unit rate total amount")
                                 for item in records(product.get(key)) if item.get("amount") not in (0, "0")])

    details("Project details", fields(data, "category category_ref_no designer_name estimator_name "
            "work_description specification" + (" contact_number site_address" if internal else "")))
    details("Commercial terms", fields(data, "terms_conditions"))
    options = records(data.get("options"))
    selected = data.get("active_option_index") or 0
    if selected not in range(len(options)):
        selected = 0
    add("Quotation options (INR)", [
        {"Option": str(opt.get("title") or opt.get("name") or opt.get("option_key") or f"Option {i + 1}")
         + (" (selected)" if i == selected else ""),
         **fields(opt, "description rounded_total gst_percent gst_amount grand_total")}
        for i, opt in enumerate(options)
    ])
    for index, option in enumerate(options or [{}]):
        prefix = f"Option {index + 1} / " if len(options) > 1 else ""
        products = records(option.get("products") or option.get("line_items") or option.get("items"))
        if index == selected and not products:
            products = records(data.get("products")) or records(data.get("quotation_line_items"))
        add(prefix + "Adjustments", [fields(a, "name label description type value amount")
                                     for a in records(option.get("custom_adjustments"))])
        for i, product in enumerate(products):
            title = prefix + str(product.get("title") or product.get("name") or f"Product {i + 1}")
            if internal:
                for key in ("images", "frame_images", "mockup_image"):
                    collect_images(title, product.get(key))
            details(title, fields(product, "category designer_name estimator_name specification work_description "
                                  "quantity units rate amount"))
            if internal and any(records(product.get(k)) for k in ("material_items", "frame_items", "expenses")):
                costing(title + " / ", product)
        if internal and index == selected and not any(
            records(p.get(k)) for p in products for k in ("material_items", "frame_items", "expenses")
        ):
            costing(prefix, data)

    if internal:
        for key in ("images", "frame_images", "mockup_image"):
            collect_images("Project", data.get(key))
        add("Images (Quotation Software staff login required)",
            [{"View": label, "Image": path} for path, label in images.items()])
    details("Workflow and approval", fields(data, "status approval_status approved_at" + (
        " approved_by approval_notes is_locked locked_at locked_by lock_reason" if internal else "")))
    if internal and data.get("quote_id"):
        try:
            with source_engine(SOURCE_QUOTATIONS).connect() as conn:
                events = conn.execute(text("""
                    SELECT created_at, user_name, user_designation, action_type, action_summary
                    FROM public.quotation_activity_logs WHERE quote_id = :quote_id
                    ORDER BY created_at DESC, id DESC
                """), {"quote_id": data["quote_id"]}).mappings()
                add("Activity history", [fields(e, "created_at user_name user_designation action_type action_summary")
                                         for e in events])
        except SQLAlchemyError:
            details("Activity history", {"History": "Unavailable"})
    return sections
