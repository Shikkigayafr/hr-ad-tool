"""Prevent linking a UIS account to multiple employees."""
from alembic import op

revision = "uis_unique_link"
down_revision = "uis_quota"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_employee_uis_link", "employee", ["uis_employee_id"], unique=True)


def downgrade():
    op.drop_index("ix_employee_uis_link", table_name="employee")
