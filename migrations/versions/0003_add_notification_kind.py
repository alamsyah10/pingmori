"""Add a type to notification history and pending deliveries.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("notifications", sa.Column("kind", sa.String(16), nullable=True))
    # Only the legacy outbox needs to infer the type from its message prefix.
    op.execute(
        "UPDATE notifications SET kind = CASE "
        "WHEN message LIKE 'RECOVERED | %' THEN 'recovered' ELSE 'open' END"
    )
    with op.batch_alter_table("notifications") as batch:
        batch.alter_column("kind", existing_type=sa.String(16), nullable=False)


def downgrade():
    with op.batch_alter_table("notifications") as batch:
        batch.drop_column("kind")
