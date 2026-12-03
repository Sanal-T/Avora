"""Store external feedback without requiring a customer match."""

import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("feedback", "customer_id", existing_type=sa.Uuid(), nullable=True)
    for name in ("google_response_key", "submitted_customer_name", "submitted_job_card"):
        op.add_column("feedback", sa.Column(name, sa.Text(), nullable=True))
    op.create_unique_constraint("uq_feedback_google_response_key", "feedback", ["google_response_key"])


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM feedback WHERE customer_id IS NULL LIMIT 1")).first():
        raise RuntimeError("Link imported feedback to customer records before downgrading.")
    op.drop_constraint("uq_feedback_google_response_key", "feedback", type_="unique")
    for name in ("google_response_key", "submitted_customer_name", "submitted_job_card"):
        op.drop_column("feedback", name)
    op.alter_column("feedback", "customer_id", existing_type=sa.Uuid(), nullable=False)
