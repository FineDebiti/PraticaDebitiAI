"""Add PostgreSQL immutability triggers on case_unified_dossiers and case_unified_dossier_approvals

Revision ID: g7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-02 11:30:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "g7b8c9d0e1f2"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION prevent_fase5_immutable_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Tabella immutabile Fase 5 (%) : operazione % vietata', TG_TABLE_NAME, TG_OP;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_prevent_case_unified_dossiers_mutation
            BEFORE UPDATE OR DELETE ON case_unified_dossiers
            FOR EACH ROW EXECUTE FUNCTION prevent_fase5_immutable_mutation();
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_prevent_case_unified_dossier_approvals_mutation
            BEFORE UPDATE OR DELETE ON case_unified_dossier_approvals
            FOR EACH ROW EXECUTE FUNCTION prevent_fase5_immutable_mutation();
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_prevent_case_unified_dossier_approvals_mutation "
            "ON case_unified_dossier_approvals;"
        )
        op.execute(
            "DROP TRIGGER IF EXISTS trg_prevent_case_unified_dossiers_mutation "
            "ON case_unified_dossiers;"
        )
        op.execute("DROP FUNCTION IF EXISTS prevent_fase5_immutable_mutation();")
