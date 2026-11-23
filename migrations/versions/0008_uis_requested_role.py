"""Remember the access role selected for manual assignment in UIS."""
from alembic import op
import sqlalchemy as sa

revision = "uis_requested_role"
down_revision = "uis_snapshot"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("employee", sa.Column("uis_requested_role", sa.String(40), nullable=True))


def downgrade():
    with op.batch_alter_table("employee") as batch:
        batch.drop_column("uis_requested_role")
