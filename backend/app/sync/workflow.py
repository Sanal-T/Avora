"""Designer Scheduler status names and section membership."""

LEGACY = {
    "details pending": "enquiry",
    "proposal approval pending": "proposal",
    "site visit": "reccee", "site visit scheduled": "reccee", "measurement pending": "reccee",
    "designing": "design - in progress", "re designing": "design - in progress",
    "design approval pending": "design - approval pending",
    "quote pending": "quotation - pending", "quote sent": "quotation - send",
    "sent to client": "quotation - send", "sent to customer": "quotation - send", "sent to costumer": "quotation - send",
    "quote approval pending": "quote - approval pending", "work confirmed": "quote - confirmed",
    "production": "production - work in progress", "under production": "production - work in progress",
    "printing": "production - work in progress", "cutting": "production - work in progress",
    "under installation": "installation - progress", "erection pending": "installation - pending",
    "dropped": "quote - dropped", "drop works": "quote - dropped",
}

STAGES = ("enquiry", "proposal", "reccee", "design", "estimation", "quotation", "quote",
          "production", "installation", "billing", "payment", "feedback")


def normalize_status(value):
    status = (value or "").strip().lower()
    return LEGACY.get(status, status)


def stage_of(value):
    stage = normalize_status(value).split(" - ", 1)[0]
    return stage if stage in STAGES else None


def stage_status(row, stage):
    """Current or last observed status in one stage; do not infer skipped stages."""
    if stage_of(row.source_status) == stage:
        return row.source_status
    for event in reversed(row.workflow_history or []):
        for key in ("to_status", "from_status"):
            status = event.get(key)
            if stage_of(status) == stage:
                return status
    return None


def is_confirmed(value):
    normalized = normalize_status(value)
    return normalized in {"quote - confirmed", "completed"} or stage_of(normalized) in STAGES[7:]


def is_dropped(value):
    return normalize_status(value) == "quote - dropped"


def design_history_status(row):
    if stage_of(row.source_status) == "design":
        return "In Progress"
    if stage_status(row, "design") and stage_of(row.source_status) in STAGES[4:]:
        return "Completed"
    if row.design_approved_date and stage_of(row.source_status) in STAGES[4:]:
        return "Completed"
    return None
