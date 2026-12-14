"""Add drop_reason column to designs table."""
import sqlalchemy as sa
from alembic import op

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"


def upgrade():
    op.add_column("designs", sa.Column("drop_reason", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("designs", "drop_reason")
