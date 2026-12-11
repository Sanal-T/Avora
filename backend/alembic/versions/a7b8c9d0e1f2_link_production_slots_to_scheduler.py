"""Link Avora production slots to Designer Scheduler jobs."""

import sqlalchemy as sa
from alembic import op

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("production_slots", sa.Column("scheduler_job_id", sa.String(128), nullable=True))


def downgrade() -> None:
    op.drop_column("production_slots", "scheduler_job_id")
