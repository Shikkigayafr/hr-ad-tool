"""Store the last successful UIS employee directory refresh."""
from alembic import op
import sqlalchemy as sa

revision = "uis_snapshot"
down_revision = "uis_unique_link"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "uis_snapshot",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("profiles", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table("uis_snapshot")
