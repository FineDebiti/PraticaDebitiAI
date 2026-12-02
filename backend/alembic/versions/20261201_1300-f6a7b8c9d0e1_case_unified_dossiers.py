"""Add immutable case_unified_dossiers and case_unified_dossier_approvals tables for Fase 5

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-01 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "case_unified_dossiers",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("case_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("assessment_date", sa.String(), nullable=False),
        sa.Column("dossier_sha256", sa.String(), nullable=False),
        sa.Column("source_state_fingerprint", sa.String(), nullable=False),
        sa.Column("qwen_status", sa.String(), nullable=False),
        sa.Column("dossier_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_id", "version", name="uq_case_unified_dossier_case_version"),
    )
    op.create_index("ix_case_unified_dossiers_case_id", "case_unified_dossiers", ["case_id"], unique=False)
    op.create_index("ix_case_unified_dossiers_dossier_sha256", "case_unified_dossiers", ["dossier_sha256"], unique=False)
    op.create_index(
        "ix_case_unified_dossiers_source_state_fingerprint",
        "case_unified_dossiers",
        ["source_state_fingerprint"],
        unique=False,
    )

    op.create_table(
        "case_unified_dossier_approvals",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("dossier_id", sa.String(), nullable=False),
        sa.Column("case_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("approved_dossier_sha256", sa.String(), nullable=False),
        sa.Column("approved_source_state_fingerprint", sa.String(), nullable=False),
        sa.Column("decision", sa.String(), nullable=False),
        sa.Column("professionista_dichiarato", sa.String(), nullable=False),
        sa.Column("identity_authenticated", sa.Boolean(), nullable=False),
        sa.Column("anomalies_acknowledged_codes", sa.JSON(), nullable=False),
        sa.Column("documented_data_confirmed", sa.Boolean(), nullable=False),
        sa.Column("ccii_pending_acknowledged", sa.Boolean(), nullable=False),
        sa.Column("client_release_requested", sa.Boolean(), nullable=False),
        sa.Column("client_release_authorized", sa.Boolean(), nullable=False),
        sa.Column("approval_payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["dossier_id"], ["case_unified_dossiers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_case_unified_dossier_approvals_dossier_id",
        "case_unified_dossier_approvals",
        ["dossier_id"],
        unique=False,
    )
    op.create_index(
        "ix_case_unified_dossier_approvals_case_id",
        "case_unified_dossier_approvals",
        ["case_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_case_unified_dossier_approvals_case_id", table_name="case_unified_dossier_approvals")
    op.drop_index("ix_case_unified_dossier_approvals_dossier_id", table_name="case_unified_dossier_approvals")
    op.drop_table("case_unified_dossier_approvals")
    op.drop_index("ix_case_unified_dossiers_source_state_fingerprint", table_name="case_unified_dossiers")
    op.drop_index("ix_case_unified_dossiers_dossier_sha256", table_name="case_unified_dossiers")
    op.drop_index("ix_case_unified_dossiers_case_id", table_name="case_unified_dossiers")
    op.drop_table("case_unified_dossiers")
