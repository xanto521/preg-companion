"""Store parsed lab reports and their result lines."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lab_report",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("pregnancy_id", sa.Integer(), sa.ForeignKey("pregnancy.id"), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("report_type", sa.Text()),
        sa.Column("hospital", sa.Text()),
        sa.Column("hospital_second", sa.Text()),
        sa.Column("department", sa.Text()),
        sa.Column("doctor", sa.Text()),
        sa.Column("patient_name", sa.Text()),
        sa.Column("patient_type", sa.Text()),
        sa.Column("medical_record_no", sa.Text()),
        sa.Column("diagnosis", sa.Text()),
        sa.Column("sample_id", sa.Text()),
        sa.Column("sample_type", sa.Text()),
        sa.Column("sampling_at", sa.DateTime()),
        sa.Column("received_at", sa.DateTime()),
        sa.Column("reported_at", sa.DateTime()),
        sa.Column("tester", sa.Text()),
        sa.Column("reviewer", sa.Text()),
        sa.Column("ga_days", sa.Integer()),
        sa.Column("summary", sa.Text()),
        sa.Column("viewer_visible", sa.Boolean(), server_default=sa.true()),
        sa.Column("viewer_note", sa.Text()),
        sa.Column("raw", sa.JSON()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime()),
    )
    op.create_index("ix_lab_report_date", "lab_report", ["pregnancy_id", "report_date"])
    op.create_table(
        "lab_result",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("lab_report.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("item_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("short_name", sa.Text()),
        sa.Column("value_num", sa.Float()),
        sa.Column("value_text", sa.Text()),
        sa.Column("unit", sa.Text()),
        sa.Column("ranges", sa.JSON()),
    )
    op.create_index("ix_lab_result_item", "lab_result", ["item_code"])
    op.create_index("ix_lab_result_report", "lab_result", ["report_id"])


def downgrade() -> None:
    op.drop_index("ix_lab_result_report", table_name="lab_result")
    op.drop_index("ix_lab_result_item", table_name="lab_result")
    op.drop_table("lab_result")
    op.drop_index("ix_lab_report_date", table_name="lab_report")
    op.drop_table("lab_report")
