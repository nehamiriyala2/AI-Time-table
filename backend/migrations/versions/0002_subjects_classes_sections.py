"""subjects, academic years, grade classes and sections

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12

* subjects: + code (unique), description, is_practical, active
* new academic_years and grade_classes (a grade within one academic year)
* school_classes (= sections) now belong to one grade_class / academic year through a composite FK

Existing data is preserved.  Subjects get a placeholder code `S001`... (edit them in the UI).  If sections already
exist they are attached to a single academic year named "Migrated" (the calendar year of the upgrade, marked
current so the solver keeps scheduling them) and to one grade_class per distinct grade.  A database with no
sections gets no rows invented.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- subjects ---------------------------------------------------------------------------
    op.add_column("subjects", sa.Column("code", sa.String(length=20), nullable=True))
    op.add_column("subjects", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("subjects", sa.Column("is_practical", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("subjects", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.execute("UPDATE subjects SET code = 'S' || lpad(id::text, 3, '0')")
    op.alter_column("subjects", "code", nullable=False)
    op.alter_column("subjects", "is_practical", server_default=None)
    op.alter_column("subjects", "active", server_default=None)
    op.create_unique_constraint(op.f("uq_subjects_code"), "subjects", ["code"])

    # ---- academic_years / grade_classes -----------------------------------------------------
    op.create_table(
        "academic_years",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.CheckConstraint("end_date > start_date", name=op.f("ck_academic_years_dates_ordered")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_years")),
        sa.UniqueConstraint("name", name=op.f("uq_academic_years_name")),
    )
    op.create_index("uq_one_current_academic_year", "academic_years", ["is_current"], unique=True,
                    postgresql_where=sa.text("is_current"))
    op.create_table(
        "grade_classes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("academic_year_id", sa.Integer(), nullable=False),
        sa.Column("grade", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("grade between 1 and 12", name=op.f("ck_grade_classes_grade_range")),
        sa.ForeignKeyConstraint(["academic_year_id"], ["academic_years.id"],
                                name=op.f("fk_grade_classes_academic_year_id_academic_years"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grade_classes")),
        sa.UniqueConstraint("academic_year_id", "grade", name=op.f("uq_grade_classes_academic_year_id")),
        sa.UniqueConstraint("id", "academic_year_id", "grade", name="uq_grade_classes_identity"),
    )

    # ---- school_classes (sections) ----------------------------------------------------------
    op.add_column("school_classes", sa.Column("class_id", sa.Integer(), nullable=True))
    op.add_column("school_classes", sa.Column("academic_year_id", sa.Integer(), nullable=True))
    op.execute("""
        INSERT INTO academic_years (name, start_date, end_date, is_current)
        SELECT 'Migrated', date_trunc('year', now())::date, (date_trunc('year', now()) + interval '1 year - 1 day')::date, true
        WHERE EXISTS (SELECT 1 FROM school_classes)
    """)
    op.execute("""
        INSERT INTO grade_classes (academic_year_id, grade, active)
        SELECT (SELECT id FROM academic_years WHERE name = 'Migrated'), g.grade, true
        FROM (SELECT DISTINCT grade FROM school_classes) g
        WHERE EXISTS (SELECT 1 FROM academic_years WHERE name = 'Migrated')
    """)
    op.execute("""
        UPDATE school_classes sc
        SET class_id = gc.id, academic_year_id = gc.academic_year_id
        FROM grade_classes gc
        WHERE gc.grade = sc.grade AND gc.academic_year_id = (SELECT id FROM academic_years WHERE name = 'Migrated')
    """)
    op.alter_column("school_classes", "class_id", nullable=False)
    op.alter_column("school_classes", "academic_year_id", nullable=False)
    op.drop_constraint("uq_school_classes_grade", "school_classes", type_="unique")
    op.create_unique_constraint(op.f("uq_school_classes_class_id"), "school_classes", ["class_id", "section"])
    op.create_foreign_key(
        op.f("fk_school_classes_class_id_grade_classes"), "school_classes", "grade_classes",
        ["class_id", "academic_year_id", "grade"], ["id", "academic_year_id", "grade"], ondelete="RESTRICT")
    op.create_index("ix_school_classes_academic_year_id", "school_classes", ["academic_year_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_school_classes_academic_year_id", table_name="school_classes")
    op.drop_constraint("fk_school_classes_class_id_grade_classes", "school_classes", type_="foreignkey")
    op.drop_constraint("uq_school_classes_class_id", "school_classes", type_="unique")
    # Lossy by nature: the same grade+section may exist in several academic years, which the old schema forbids.
    # The recreate below fails loudly in that case instead of silently dropping sections.
    op.create_unique_constraint("uq_school_classes_grade", "school_classes", ["grade", "section"])
    op.drop_column("school_classes", "academic_year_id")
    op.drop_column("school_classes", "class_id")
    op.drop_table("grade_classes")
    op.drop_index("uq_one_current_academic_year", table_name="academic_years", postgresql_where=sa.text("is_current"))
    op.drop_table("academic_years")
    op.drop_constraint("uq_subjects_code", "subjects", type_="unique")
    op.drop_column("subjects", "active")
    op.drop_column("subjects", "is_practical")
    op.drop_column("subjects", "description")
    op.drop_column("subjects", "code")
