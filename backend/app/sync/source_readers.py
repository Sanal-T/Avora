"""Read operational records from the databases that own them."""
from functools import lru_cache
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, text

from app.sync.config import get_sync_config
from app.sync.mapper import extract_selected_quotation_option, parse_datetime, parse_decimal, SOURCE_QUOTATIONS, SOURCE_SCHEDULER
from app.models.sync_mirrors import SyncComplaint, SyncDesignTask, SyncEnquiry, SyncQuotation, SyncWorkConfirmed


# Table names, date expressions, and selectable columns are application constants.
SOURCES = {
    SyncDesignTask: ("tasks", "task_date", "status, deadline_at", "title, description, priority, user_id, total_active_seconds, completed_at", ("title", "description")),
    SyncEnquiry: ("enquiries_register", "start_date", "status", "sl_no, department, sub_category, project_name, quotation_amount, priority, target_date, remarks, client_name, site_location, designer_name, quotation_number, job_card_no, linked_task_id", ("project_name", "client_name", "quotation_number", "job_card_no")),
    SyncQuotation: ("quotations", "quote_date", "status, approval_status, grand_total", "quote_no, quote_id, quote_version, project_name, client_name, place, approved_at, rounded_total, tax_percent, tax_amount, active_option_index, options", ("quote_no", "quote_id", "project_name", "client_name")),
    SyncWorkConfirmed: ("accounts_work_confirmed", "job_card_date", "production_status", "job_card_no, project_name, client_name, confirmed_quotation_no, quotation_amount", ("job_card_no", "project_name", "client_name")),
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


def read_original_rows(db, model, date_from, date_to, *, records=False, search=None, include_details=False, offset=0, limit=None):
    table, day, summary_fields, record_fields, searchable = SOURCES[model]
    system = SOURCE_QUOTATIONS if model is SyncQuotation else SOURCE_SCHEDULER
    if not source_enabled(system):
        return []
    fields = f"id, {day}, created_at, updated_at, {summary_fields}"
    filters = ["NOT COALESCE(is_break, false)"] if model is SyncDesignTask else []
    params = {}
    for bound, op, value in (("start", ">=", date_from), ("end", "<=", date_to)):
        if value:
            filters.append(f"COALESCE({day}::date, created_at::date) {op} :{bound}")
            params[bound] = value
    if records:
        fields += ", " + record_fields
        if model is SyncQuotation and include_details:
            fields += ", quotation_line_items, products"
    if search:
        filters.append("(" + " OR ".join(f"CAST({column} AS text) ILIKE :term" for column in searchable) + ")")
        params["term"] = f"%{search.strip()}%"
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
        cols = [model.source_pk, model.id]
        if hasattr(model, "avora_customer_id"):
            cols.append(model.avora_customer_id)
        identities = {r[0]: r for r in db.query(*cols).filter(model.source_system == system).all()}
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
        row.last_synced_at = row.source_updated_at or row.source_created_at or parse_datetime(str(data[day]))
        if records:
            identity = identities.get(pk)
            row.id = identity[1] if identity else uuid5(NAMESPACE_URL, f"avora/{system}/{table}/{pk}")
            if identity and len(identity) == 3:
                row.avora_customer_id = identity[2]
        if model is SyncQuotation:
            row.source_grand_total = parse_decimal(data["grand_total"])
            if records:
                for key, value in extract_selected_quotation_option(data).items():
                    setattr(row, key, value)
        if model is SyncEnquiry and data.get("linked_task_id") is not None:
            row.linked_task_source_pk = str(data["linked_task_id"])
        if model is SyncDesignTask:
            row.deadline_at = parse_datetime(data["deadline_at"])
            row.assignee_source_pk = str(data.get("user_id") or "")
        result.append(row)
    return result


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
