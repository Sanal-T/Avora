"""Supplementary dates for the attention centre."""
import sqlalchemy as sa
from alembic import op

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"


def upgrade():
    op.create_table(
        "attention_dates",
        sa.Column("record_key", sa.String(180), primary_key=True),
        sa.Column("event_date", sa.Date(), nullable=False),
    )


def downgrade():
    op.drop_table("attention_dates")
