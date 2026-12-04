"""Add users, revoked_sessions, subjects tables and nullable cases.subject_id

Revision ID: h8c9d0e1f2a3
Revises: g7b8c9d0e1f2
Create Date: 2026-12-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h8c9d0e1f2a3"
down_revision: Union[str, None] = "g7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("organization_id", sa.String(), nullable=True),
            sa.Column("username", sa.String(), nullable=False),
            sa.Column("email", sa.String(), nullable=False, server_default=""),
            sa.Column("full_name", sa.String(), nullable=False, server_default=""),
            sa.Column("role", sa.String(), nullable=False, server_default="Collaboratore"),
            sa.Column("password_hash", sa.String(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("last_login_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_users_username", "users", ["username"], unique=True)

    if not inspector.has_table("revoked_sessions"):
        op.create_table(
            "revoked_sessions",
            sa.Column("jti", sa.String(), nullable=False),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(), nullable=False),
            sa.Column("expires_at", sa.Integer(), nullable=False, server_default="0"),
            sa.PrimaryKeyConstraint("jti"),
        )
        op.create_index("ix_revoked_sessions_user_id", "revoked_sessions", ["user_id"], unique=False)

    if not inspector.has_table("subjects"):
        op.create_table(
            "subjects",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("organization_id", sa.String(), nullable=True),
            sa.Column("subject_kind", sa.String(), nullable=False, server_default="persona_fisica"),
            sa.Column("display_name", sa.String(), nullable=False, server_default=""),
            sa.Column("first_name", sa.String(), nullable=False, server_default=""),
            sa.Column("last_name", sa.String(), nullable=False, server_default=""),
            sa.Column("company_name", sa.String(), nullable=False, server_default=""),
            sa.Column("tax_code", sa.String(), nullable=False, server_default=""),
            sa.Column("vat", sa.String(), nullable=False, server_default=""),
            sa.Column("legal_form_hint", sa.String(), nullable=False, server_default=""),
            sa.Column("email", sa.String(), nullable=False, server_default=""),
            sa.Column("phone", sa.String(), nullable=False, server_default=""),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_subjects_tax_code", "subjects", ["tax_code"], unique=False)
        op.create_index("ix_subjects_vat", "subjects", ["vat"], unique=False)

    existing_cols = {c["name"] for c in inspector.get_columns("cases")}
    if "subject_id" not in existing_cols:
        with op.batch_alter_table("cases") as batch_op:
            batch_op.add_column(sa.Column("subject_id", sa.String(), nullable=True))
            batch_op.create_index("ix_cases_subject_id", ["subject_id"], unique=False)
            batch_op.create_foreign_key("fk_cases_subject_id", "subjects", ["subject_id"], ["id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {c["name"] for c in inspector.get_columns("cases")}
    if "subject_id" in existing_cols:
        with op.batch_alter_table("cases") as batch_op:
            batch_op.drop_constraint("fk_cases_subject_id", type_="foreignkey")
            batch_op.drop_index("ix_cases_subject_id")
            batch_op.drop_column("subject_id")

    if inspector.has_table("subjects"):
        op.drop_index("ix_subjects_vat", table_name="subjects")
        op.drop_index("ix_subjects_tax_code", table_name="subjects")
        op.drop_table("subjects")

    if inspector.has_table("revoked_sessions"):
        op.drop_index("ix_revoked_sessions_user_id", table_name="revoked_sessions")
        op.drop_table("revoked_sessions")

    if inspector.has_table("users"):
        op.drop_index("ix_users_username", table_name="users")
        op.drop_table("users")
