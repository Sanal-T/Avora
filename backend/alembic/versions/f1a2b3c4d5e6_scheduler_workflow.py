"""Preserve Designer Scheduler workflow history in the read-only mirror."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f1a2b3c4d5e6"
down_revision = "e1f2a3b4c5d6"


def upgrade():
    op.add_column("sync_enquiries", sa.Column("workflow_history", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=True))
    op.add_column("sync_enquiries", sa.Column("workflow_review_required", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("sync_enquiries", "workflow_review_required")
    op.drop_column("sync_enquiries", "workflow_history")
