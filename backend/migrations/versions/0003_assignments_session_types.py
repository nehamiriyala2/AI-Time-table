"""teacher assignments get an id + active flag; requirements get a session type

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-15

* teacher_section_eligibility: composite primary key (teacher_id, section_id) -> surrogate `id` primary key with a
  UNIQUE (teacher_id, section_id), plus `active`.  Every existing row is kept and stays active.
* section_subject_requirements: + session_type (REGULAR | LAB | PRACTICAL | ACTIVITY), existing rows REGULAR.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(op.f("pk_teacher_section_eligibility"), "teacher_section_eligibility", type_="primary")
    op.execute("ALTER TABLE teacher_section_eligibility ADD COLUMN id SERIAL")  # existing rows are numbered
    op.create_primary_key(op.f("pk_teacher_section_eligibility"), "teacher_section_eligibility", ["id"])
    op.create_unique_constraint(op.f("uq_teacher_section_eligibility_teacher_id"), "teacher_section_eligibility",
                                ["teacher_id", "section_id"])
    op.add_column("teacher_section_eligibility", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.alter_column("teacher_section_eligibility", "active", server_default=None)

    op.add_column("section_subject_requirements",
                  sa.Column("session_type", sa.String(length=10), nullable=False, server_default="REGULAR"))
    op.alter_column("section_subject_requirements", "session_type", server_default=None)
    op.create_check_constraint(op.f("ck_section_subject_requirements_session_type_valid"), "section_subject_requirements",
                               "session_type in ('REGULAR', 'LAB', 'PRACTICAL', 'ACTIVITY')")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_section_subject_requirements_session_type_valid"), "section_subject_requirements", type_="check")
    op.drop_column("section_subject_requirements", "session_type")
    op.drop_column("teacher_section_eligibility", "active")
    op.drop_constraint(op.f("uq_teacher_section_eligibility_teacher_id"), "teacher_section_eligibility", type_="unique")
    op.drop_constraint(op.f("pk_teacher_section_eligibility"), "teacher_section_eligibility", type_="primary")
    op.drop_column("teacher_section_eligibility", "id")
    op.create_primary_key(op.f("pk_teacher_section_eligibility"), "teacher_section_eligibility", ["teacher_id", "section_id"])
