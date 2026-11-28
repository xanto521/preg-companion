"""Store ultrasound reports next to lab reports."""

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lab_report",
        sa.Column("kind", sa.Text(), server_default="lab", nullable=False),
    )
    op.add_column("lab_report", sa.Column("exam_item", sa.Text()))
    op.add_column("lab_report", sa.Column("instrument", sa.Text()))
    op.add_column("lab_report", sa.Column("body", sa.JSON()))
    op.add_column("lab_report", sa.Column("impressions", sa.JSON()))


def downgrade() -> None:
    with op.batch_alter_table("lab_report") as batch:
        batch.drop_column("impressions")
        batch.drop_column("body")
        batch.drop_column("instrument")
        batch.drop_column("exam_item")
        batch.drop_column("kind")
