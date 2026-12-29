"""Read operational records from the databases that own them."""
from datetime import datetime, timezone
from functools import lru_cache
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, text

from app.sync.config import get_sync_config
from app.sync.mapper import extract_selected_quotation_option, parse_date, parse_datetime, parse_decimal, parse_json_value, SOURCE_QUOTATIONS, SOURCE_SCHEDULER
from app.models.sync_mirrors import SyncComplaint, SyncDesignTask, SyncEnquiry, SyncQuotation


ENQUIRY_DETAILS = (
    "department", "sub_category", "target_date", "site_visit_date", "site_supervisor_name",
    "design_assigned_date", "design_approved_date", "linked_task_id", "linked_task_title",
    "is_quote_requested", "quote_done_date", "quotation_number", "linked_quotation_id",
    "job_card_no", "job_card_date", "production_added_at", "follow_up_date", "follow_up_notes",
    "created_by_name", "remarks",
)
ENQUIRY_FINANCE = (
    "design_advance_status", "design_advance_amount", "execution_advance_status",
    "execution_advance_amount", "final_balance_amount",
)


# Table names, date expressions, and selectable columns are application constants.
SOURCES = {
    SyncDesignTask: ("tasks", "task_date", "status, deadline_at", "title, description, priority, user_id, total_active_seconds, completed_at, reason", ("title", "description", "reason")),
    SyncEnquiry: ("enquiries_register", "start_date", "status", "sl_no, department, sub_category, project_name, client_phone, client_email, quotation_amount, priority, target_date, remarks, client_name, site_location, designer_name, quotation_number, job_card_no, linked_task_id", ("project_name", "client_name", "client_phone", "client_email", "designer_name", "site_location", "quotation_number", "job_card_no", "sl_no")),
    SyncQuotation: ("quotations", "quote_date", "status, approval_status, grand_total", "quote_no, quote_id, quote_version, project_name, client_name, place, approved_at, rounded_total, tax_percent, tax_amount, active_option_index, options", ("quote_no", "quote_id", "project_name", "client_name")),
    SyncComplaint: ("complaints_register", "complaint_date", "status", "sl_no, category, complaint_details, rectified_by, resolution_notes, rectified_date, client_name, client_phone, linked_task_title", ("category",)),
}


@lru_cache
def source_engine(system):
    config = get_sync_config()
    url = config.normalized_quotations_url if system == SOURCE_QUOTATIONS else config.normalized_scheduler_url
    return create_engine(url, pool_pre_ping=True, connect_args={
        "connect_timeout": config.sync_connect_timeout_seconds,
        "options": f"-c default_transaction_read_only=on -c statement_timeout={config.sync_statement_timeout_ms}",
    })


def uses_original_databases(db):
    return db.get_bind().dialect.name == "postgresql"


def source_enabled(system):
    config = get_sync_config()
    return config.sync_enable_quotations if system == SOURCE_QUOTATIONS else config.sync_enable_scheduler


def uses_scheduler_workflow(db):
    return uses_original_databases(db) and source_enabled(SOURCE_SCHEDULER)


def read_original_rows(db, model, date_from, date_to, *, records=False, search=None, include_details=False, offset=0, limit=None, source_status=None, quotation_id=None, enquiry_id=None):
    table, day, summary_fields, record_fields, searchable = SOURCES[model]
    system = SOURCE_QUOTATIONS if model is SyncQuotation else SOURCE_SCHEDULER
    if not source_enabled(system):
        return []
    fields = f"id, {day}, created_at, updated_at, {summary_fields}"
    filters = ["NOT COALESCE(is_break, false)"] if model is SyncDesignTask else []
    params = {}
    record_id = quotation_id if model is SyncQuotation else enquiry_id
    if record_id is not None:
        # Older links use mirror IDs. New source-only rows use deterministic UUIDs.
        pk = db.query(model.source_pk).filter(model.id == record_id, model.source_system == system).scalar()
        if pk is None:
            with source_engine(system).connect() as conn:
                pk = next((key for key in conn.scalars(text(f"SELECT id FROM public.{table}"))
                           if uuid5(NAMESPACE_URL, f"avora/{system}/{table}/{key}") == record_id), None)
        if pk is None:
            return []
        filters.append("id = :pk")
        params["pk"] = pk
    if quotation_id is not None and model is SyncQuotation:
        fields += """, site_address, contact_number, designer_name, estimator_name, category,
            category_ref_no, specification, work_description, terms_conditions, approval_notes,
            approved_by, material_items, material_total, expenses, expenses_total, frame_items,
            frame_total, subtotal, profit_percent, profit_amount, pre_tax_total, is_locked,
            locked_at, locked_by, lock_reason, images, frame_images, mockup_image, xmin::text AS row_revision"""
    if source_status:
        status_filter = "lower(trim(status)) = :source_status"
        if model is SyncEnquiry and source_status == "dropped":
            status_filter = f"""({status_filter} OR EXISTS (
                SELECT 1 FROM jsonb_array_elements(COALESCE(to_jsonb(enquiries_register)->'workflow_history', '[]'::jsonb)) event
                WHERE lower(event->>'to_status') = 'dropped'
            ))"""
        filters.append(status_filter)
        params["source_status"] = source_status
    for bound, op, value in (("start", ">=", date_from), ("end", "<=", date_to)):
        if value:
            filters.append(f"COALESCE(NULLIF(trim({day}::text), '')::date, NULLIF(trim(created_at::text), '')::date) {op} :{bound}")
            params[bound] = value
    # JSON lookup also supports Scheduler instances awaiting the additive migration.
    drop_reason = "CASE WHEN lower(trim(status)) IN ('dropped', 'drop works', 'quote - dropped') THEN to_jsonb(enquiries_register)->>'drop_reason' END"
    if model is SyncEnquiry:
        fields += ", COALESCE(to_jsonb(enquiries_register)->'workflow_history', '[]'::jsonb) AS workflow_history, COALESCE((to_jsonb(enquiries_register)->>'workflow_review_required')::boolean, false) AS workflow_review_required"
    if records:
        fields += ", " + record_fields
        if model is SyncEnquiry:
            fields += f", {drop_reason} AS drop_reason, design_assigned_date, design_approved_date, linked_work_confirmed_id, job_card_date"
            fields += """, to_jsonb(enquiries_register)->>'reference' AS reference"""
            if include_details:
                fields += """, to_jsonb(enquiries_register) AS scheduler_data,
                    CASE WHEN linked_task_id IS NOT NULL THEN
                      COALESCE((SELECT t.status FROM public.tasks t WHERE t.id = enquiries_register.linked_task_id),
                               'Missing task in Scheduler')
                    END AS linked_task_status"""
        if model is SyncQuotation and include_details:
            fields += ", quotation_line_items, products"
    if search:
        search_fields = [f"CAST({column} AS text) ILIKE :term" for column in searchable]
        if model is SyncEnquiry:
            search_fields.append(f"({drop_reason}) ILIKE :term")
        filters.append("(" + " OR ".join(search_fields) + ")")
        term = search.strip()
        if model is SyncEnquiry and term.upper().startswith("ENQ-") and term[4:].isdecimal():
            params["term"] = term[4:]
        else:
            params["term"] = f"%{term}%"
    sql = f"SELECT {fields} FROM public.{table}"
    if filters:
        sql += " WHERE " + " AND ".join(filters)
    if records:
        sql += f" ORDER BY {day} DESC NULLS LAST, updated_at DESC NULLS LAST, id DESC"
    if limit is not None:
        sql += " LIMIT :limit OFFSET :offset"
        params.update(limit=limit, offset=offset)
    with source_engine(system).connect() as conn:
        raw = conn.execute(text(sql), params).mappings().all()
    # Keep existing Avora links and customer associations when present. Business
    # fields and record membership always come from the source query above.
    identities = {}
    if records and raw and limit is None:
        cols = [model.source_pk, model.id, model.last_synced_at]
        if hasattr(model, "avora_customer_id"):
            cols.append(model.avora_customer_id)
        identity_query = db.query(*cols).filter(model.source_system == system)
        if record_id is not None:
            identity_query = identity_query.filter(model.id == record_id)
        identities = {r[0]: r for r in identity_query.all()}
    result = []
    for data in raw:
        pk = str(data["id"])
        row = model()
        for key, value in data.items():
            if key != "id" and hasattr(model, key):
                setattr(row, key, value)
        row.source_pk = pk
        row.source_system = system
        row.source_status = data.get("status")
        row.source_created_at = parse_datetime(data["created_at"])
        row.source_updated_at = parse_datetime(data["updated_at"])
        identity = identities.get(pk)
        row.last_synced_at = (
            row.source_updated_at or row.source_created_at or parse_datetime(str(data[day]))
            or (identity[2] if identity else None)
            or datetime(1970, 1, 1, tzinfo=timezone.utc)
        )
        if records:
            row.id = identity[1] if identity else uuid5(NAMESPACE_URL, f"avora/{system}/{table}/{pk}")
            if identity and len(identity) == 4:
                row.avora_customer_id = identity[3]
        if model is SyncQuotation:
            if quotation_id is not None:
                row.detail_data = data
            row.source_grand_total = parse_decimal(data["grand_total"])
            if records:
                for key, value in extract_selected_quotation_option(data).items():
                    setattr(row, key, value)
                if include_details:
                    # Client-facing lines can override product names, quantities and pricing.
                    lines = parse_json_value((row.selected_opt or {}).get("quotation_line_items"))
                    for candidate in (lines, row.line_items_snapshot, row.selected_option_items, parse_json_value(data["products"])):
                        if isinstance(candidate, list) and candidate:
                            row.selected_option_items = candidate
                            break
        if model is SyncEnquiry:
            if include_details:
                source = data["scheduler_data"]
                row.scheduler_details = {key: source.get(key) for key in ENQUIRY_DETAILS + ENQUIRY_FINANCE}
                if source.get("linked_task_id") is not None:
                    row.scheduler_details["linked_task_status"] = data["linked_task_status"]
            if data.get("linked_task_id") is not None:
                row.linked_task_source_pk = str(data["linked_task_id"])
            if data.get("linked_work_confirmed_id") is not None:
                row.linked_work_confirmed_source_pk = str(data["linked_work_confirmed_id"])
        if model is SyncDesignTask:
            row.deadline_at = parse_datetime(data["deadline_at"])
            row.assignee_source_pk = str(data.get("user_id") or "")
        if model is SyncComplaint and records:
            row.rectified_date = parse_date(data["rectified_date"])
        result.append(row)
    return result


def scheduler_task_titles():
    with source_engine(SOURCE_SCHEDULER).connect() as conn:
        return {f"D-{row.id:04d}": row.title for row in conn.execute(text("SELECT id, title FROM public.tasks"))}


def read_original_production(date_from, date_to, *, workflow_only=False, offset=0, limit=None):
    if not source_enabled(SOURCE_SCHEDULER):
        return []
    production_predicate = "(lower(trim(status)) LIKE 'production - %' OR lower(trim(status)) IN ('production', 'under production', 'printing', 'cutting'))"
    status_filter = f"""({production_predicate} OR production_added_at IS NOT NULL OR EXISTS (
        SELECT 1 FROM jsonb_array_elements(COALESCE(to_jsonb(enquiries_register)->'workflow_history', '[]'::jsonb)) event
        WHERE lower(event->>'to_status') LIKE 'production - %' OR lower(event->>'to_status') IN ('production', 'under production', 'printing', 'cutting')
    ))"""
    sql = f"""
        WITH production_enquiries AS (
            SELECT * FROM public.enquiries_register
            WHERE {status_filter}
        ), production_register AS (
            SELECT 'enquiry-' || e.id::text AS id, e.id::text AS enquiry_id,
                   e.sl_no AS enquiry_number, e.job_card_no,
                   NULLIF(trim(e.job_card_date::text), '')::date AS job_card_date,
                   e.project_name, e.client_name, e.quotation_number AS confirmed_quotation_no,
                   e.quotation_amount,
                   CASE WHEN {production_predicate.replace("status", "e.status")} THEN e.status
                        ELSE COALESCE((
                            SELECT event->>'to_status'
                            FROM jsonb_array_elements(COALESCE(to_jsonb(e)->'workflow_history', '[]'::jsonb)) WITH ORDINALITY AS h(event, sequence)
                            WHERE lower(event->>'to_status') LIKE 'production - %' OR lower(event->>'to_status') IN ('production', 'under production', 'printing', 'cutting')
                            ORDER BY sequence DESC LIMIT 1
                        ), 'Production - Details Sent to Production') END AS production_status,
                   e.status AS current_workflow_status, e.remarks,
                   e.created_at AS source_created_at, e.updated_at, e.production_added_at AS added_at,
                   COALESCE(NULLIF(trim(e.job_card_date::text), '')::date, e.updated_at::date, e.created_at::date) AS record_date
            FROM production_enquiries e
    """
    if not workflow_only:
        sql += """
            UNION ALL
            SELECT w.id::text, NULL, NULL, w.job_card_no,
                   NULLIF(trim(w.job_card_date::text), '')::date,
                   w.project_name, w.client_name, w.confirmed_quotation_no,
                   w.quotation_amount, w.production_status, NULL, NULL, w.created_at, w.updated_at,
                   NULLIF(trim(w.created_at::text), '')::timestamptz,
                   COALESCE(NULLIF(trim(w.job_card_date::text), '')::date, w.created_at::date)
            FROM public.accounts_work_confirmed w
            WHERE NOT EXISTS (SELECT 1 FROM public.enquiries_register er WHERE er.linked_work_confirmed_id = w.id OR (NULLIF(lower(trim(er.job_card_no)), '') = lower(trim(w.job_card_no))))
            AND NOT EXISTS (
                SELECT 1 FROM production_enquiries e
                WHERE e.linked_work_confirmed_id = w.id
                   OR (NULLIF(lower(trim(e.job_card_no)), '') = lower(trim(w.job_card_no)))
            )
        """
    sql += """
        )
        SELECT id, enquiry_id, enquiry_number, job_card_no, job_card_date,
               project_name, client_name, confirmed_quotation_no, quotation_amount,
               production_status, current_workflow_status, remarks, source_created_at, record_date, added_at
        FROM production_register
        WHERE 1=1
    """
    params = {}
    if date_from:
        sql += " AND record_date >= :date_from"
        params["date_from"] = date_from
    if date_to:
        sql += " AND record_date <= :date_to"
        params["date_to"] = date_to
    if limit is not None:
        sql += " ORDER BY record_date DESC NULLS LAST, updated_at DESC NULLS LAST, id DESC LIMIT :limit OFFSET :offset"
        params.update(limit=limit, offset=offset)
    with source_engine(SOURCE_SCHEDULER).connect() as conn:
        return conn.execute(text(sql), params).mappings().all()


def read_scheduler_finance_totals():
    if not source_enabled(SOURCE_SCHEDULER):
        return None
    with source_engine(SOURCE_SCHEDULER).connect() as conn:
        return conn.execute(text("""
            SELECT confirmed.jobs, confirmed.advances, confirmed.receivables,
                   purchases.purchase_count, purchases.payables
            FROM (
                SELECT count(*) AS jobs,
                       COALESCE(sum(advance_received::numeric), 0) AS advances,
                       GREATEST(COALESCE(sum(quotation_amount::numeric), 0)
                                - COALESCE(sum(advance_received::numeric), 0), 0) AS receivables
                FROM public.accounts_work_confirmed
            ) confirmed
            CROSS JOIN (
                SELECT count(*) AS purchase_count,
                       GREATEST(COALESCE(sum(amount::numeric), 0)
                                - COALESCE(sum(paid_amount::numeric), 0), 0) AS payables
                FROM public.accounts_purchases
            ) purchases
        """)).one()


def read_scheduler_accounts(ledger):
    if not source_enabled(SOURCE_SCHEDULER):
        return []
    if ledger == "billing":
        with source_engine(SOURCE_SCHEDULER).connect() as conn:
            jobs = conn.execute(text("""
                SELECT id, job_card_no AS reference, client_name AS party_name,
                       project_name AS description, bills_info
                FROM public.accounts_work_confirmed
                WHERE bills_info IS NOT NULL
            """)).mappings().all()
        documents = []
        for job in jobs:
            bills = parse_json_value(job["bills_info"])
            if not isinstance(bills, list):
                continue
            for index, bill in enumerate(bills):
                if not isinstance(bill, dict):
                    continue
                number = str(bill.get("invoice_no") or "").strip()
                if not number:
                    continue
                amount = parse_decimal(bill.get("amount"))
                bill_date = parse_date(bill.get("date"))
                documents.append({
                    "id": job["id"],
                    "reference": job["reference"],
                    "party_name": job["party_name"],
                    "description": job["description"],
                    "document_index": index,
                    "document_number": number,
                    "amount": amount if amount is not None and amount.is_finite() else None,
                    "status": str(bill.get("type") or "").strip() or "Unspecified",
                    "record_date": bill_date.isoformat() if bill_date else None,
                    "paid": None,
                    "balance": None,
                    "due_date": None,
                })
        return sorted(documents, key=lambda row: (row["record_date"] or "", row["id"], row["document_index"]), reverse=True)
    if ledger == "work-confirmed":
        sql = """
            SELECT id, job_card_no AS reference, confirmed_quotation_no AS document_number,
                   client_name AS party_name, project_name AS description, quotation_amount AS amount,
                   advance_received AS paid, balance_amount AS balance, billing_status AS status,
                   NULLIF(trim(job_card_date::text), '') AS record_date, NULL::text AS due_date
            FROM public.accounts_work_confirmed
            ORDER BY record_date DESC NULLS LAST, id DESC
        """
    else:
        sql = """
            SELECT id, purchase_no AS reference, invoice_no AS document_number,
                   vendor_name AS party_name, description, purchase_destination,
                   CASE WHEN purchase_destination = 'Site' THEN site_name END AS site_name,
                   amount, paid_amount AS paid,
                   GREATEST(amount - COALESCE(paid_amount, 0), 0) AS balance,
                   CASE WHEN amount > 0 AND paid_amount >= amount THEN 'paid'
                        ELSE payment_status END AS status,
                   NULLIF(trim(bill_date::text), '') AS record_date, NULLIF(trim(due_date::text), '') AS due_date
            FROM public.accounts_purchases
            ORDER BY record_date DESC NULLS LAST, id DESC
        """
    with source_engine(SOURCE_SCHEDULER).connect() as conn:
        return conn.execute(text(sql)).mappings().all()


def original_staff_names():
    if not source_enabled(SOURCE_SCHEDULER):
        return {}
    with source_engine(SOURCE_SCHEDULER).connect() as conn:
        return dict(conn.execute(text("SELECT id::text, name FROM public.users")).tuples().all())


def original_activity_rows():
    sources = [
        (SOURCE_QUOTATIONS, "quotations", "'Quotation'", "COALESCE(quote_no, quote_id::text, id::text)", "COALESCE(approval_status, status)", "client_name", ""),
        (SOURCE_SCHEDULER, "enquiries_register", "'Enquiry'", "concat('ENQ-', sl_no)", "status", "client_name", ""),
        (SOURCE_SCHEDULER, "tasks", "'Design'", "concat('TSK-', id)", "status", "title", "WHERE NOT COALESCE(is_break, false)"),
    ]
    rows = []
    for system, table, category, ref, status, extra, condition in sources:
        if source_enabled(system):
            sql = f"""SELECT COALESCE(updated_at, created_at) AS ts, {category} AS category,
                             {ref} AS ref_num, {status} AS status_val, {extra} AS extra_text
                      FROM public.{table} {condition} ORDER BY ts DESC NULLS LAST LIMIT 6"""
            with source_engine(system).connect() as conn:
                rows.extend(conn.execute(text(sql)).all())
    return rows
