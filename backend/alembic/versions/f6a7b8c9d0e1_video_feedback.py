"""Identify video feedback submissions and deduplicate retries."""

import sqlalchemy as sa
from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("feedback", sa.Column("video_submission_id", sa.Uuid(), nullable=True))
    op.create_unique_constraint("uq_feedback_video_submission_id", "feedback", ["video_submission_id"])


def downgrade() -> None:
    op.drop_constraint("uq_feedback_video_submission_id", "feedback", type_="unique")
    op.drop_column("feedback", "video_submission_id")
