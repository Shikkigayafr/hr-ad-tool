"""Track UIS lookups and daily request usage."""
from alembic import op
import sqlalchemy as sa

revision = "uis_quota"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("employee", sa.Column("uis_employee_id", sa.BigInteger(), nullable=True))
    op.create_table(
        "uis_daily_usage",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("requests", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("uis_daily_usage")
    with op.batch_alter_table("employee") as batch:
        batch.drop_column("uis_employee_id")
