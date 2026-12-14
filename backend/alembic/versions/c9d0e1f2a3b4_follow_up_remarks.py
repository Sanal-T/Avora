"""Store quotation remarks independently of optional activity dates."""
import sqlalchemy as sa
from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"


def upgrade():
    op.create_table(
        "quotation_follow_up_remarks",
        sa.Column("record_key", sa.String(180), primary_key=True),
        sa.Column("remarks", sa.String(2000), nullable=False),
    )


def downgrade():
    op.drop_table("quotation_follow_up_remarks")
