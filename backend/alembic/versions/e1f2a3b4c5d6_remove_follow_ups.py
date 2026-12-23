"""Remove the retired follow-up workflow and its stored reminders."""
import sqlalchemy as sa
from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"


def upgrade():
    op.execute("DELETE FROM attention_dates WHERE record_key LIKE 'follow:%' OR record_key LIKE 'local-follow:%'")
    op.execute("DELETE FROM notifications WHERE category = 'follow_up'")
    op.execute("UPDATE departments SET description = 'Manage approvals and production handover.' WHERE id = 'quotations' AND description = 'Manage follow-ups, approvals, and production handover.'")
    op.drop_table("quotation_follow_up_remarks")
    op.drop_table("quotation_follow_ups")
    op.drop_index("ix_enquiries_next_follow_up_date", table_name="enquiries")
    op.drop_column("enquiries", "next_follow_up_date")


def downgrade():
    op.add_column("enquiries", sa.Column("next_follow_up_date", sa.Date(), nullable=True))
    op.create_index("ix_enquiries_next_follow_up_date", "enquiries", ["next_follow_up_date"])
    op.create_table(
        "quotation_follow_up_remarks",
        sa.Column("record_key", sa.String(180), primary_key=True),
        sa.Column("remarks", sa.String(2000), nullable=False),
    )
    op.create_table(
        "quotation_follow_ups",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("quotation_id", sa.Uuid(), sa.ForeignKey("quotations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scheduled_date", sa.Date(), nullable=False),
        sa.Column("completed_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("outcome", sa.String(100), nullable=True),
        sa.Column("assigned_employee_id", sa.Uuid(), sa.ForeignKey("employees.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_completed", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("contacted_person", sa.String(150), nullable=True),
        sa.Column("company", sa.String(200), nullable=True),
        sa.Column("contact_method", sa.String(50), nullable=True),
        sa.Column("customer_response", sa.Text(), nullable=True),
        sa.Column("next_follow_up_date", sa.Date(), nullable=True),
    )
    for column in ("is_completed", "quotation_id", "scheduled_date", "next_follow_up_date"):
        op.create_index(f"ix_quotation_follow_ups_{column}", "quotation_follow_ups", [column])
