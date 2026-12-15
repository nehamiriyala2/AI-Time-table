"""initial schema

Revision ID: 0001
Revises: 
Create Date: 2026-12-12 18:06:56.683594

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table('period_slots',
    sa.Column('number', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('label', sa.String(length=40), nullable=False),
    sa.Column('start_time', sa.String(length=5), nullable=True),
    sa.Column('end_time', sa.String(length=5), nullable=True),
    sa.CheckConstraint("kind in ('TEACHING', 'BREAK', 'LUNCH')", name=op.f('ck_period_slots_kind_valid')),
    sa.CheckConstraint('number >= 1', name=op.f('ck_period_slots_number_positive')),
    sa.PrimaryKeyConstraint('number', name=op.f('pk_period_slots'))
    )
    op.create_table('school_classes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('grade', sa.Integer(), nullable=False),
    sa.Column('section', sa.String(length=8), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.CheckConstraint('grade between 1 and 12', name=op.f('ck_school_classes_grade_range')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_school_classes')),
    sa.UniqueConstraint('grade', 'section', name=op.f('uq_school_classes_grade'))
    )
    op.create_table('school_settings',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('working_days', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('single_teacher_per_section_subject', sa.Boolean(), nullable=False),
    sa.CheckConstraint('id = 1', name=op.f('ck_school_settings_singleton')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_school_settings'))
    )
    op.create_table('subjects',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('difficulty', sa.Integer(), nullable=False),
    sa.Column('allow_consecutive', sa.Boolean(), nullable=False),
    sa.CheckConstraint('difficulty between 1 and 3', name=op.f('ck_subjects_difficulty_range')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_subjects')),
    sa.UniqueConstraint('name', name=op.f('uq_subjects_name'))
    )
    op.create_table('timetables',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('solver_status', sa.String(length=16), nullable=True),
    sa.Column('objective_value', sa.Double(), nullable=True),
    sa.Column('best_bound', sa.Double(), nullable=True),
    sa.Column('message', sa.Text(), nullable=True),
    sa.Column('diagnostics', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('solve_stats', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('last_validation', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('created_by', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('approved_by', sa.String(length=64), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("status in ('GENERATING','DRAFT','INFEASIBLE','FAILED','APPROVED','SUPERSEDED')", name=op.f('ck_timetables_status_valid')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_timetables_version_positive')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_timetables')),
    sa.UniqueConstraint('version', name=op.f('uq_timetables_version'))
    )
    op.create_index('ix_timetables_status', 'timetables', ['status'], unique=False)
    op.create_index('uq_one_approved', 'timetables', ['status'], unique=True, postgresql_where=sa.text("status = 'APPROVED'"))
    op.create_index('uq_one_generating', 'timetables', ['status'], unique=True, postgresql_where=sa.text("status = 'GENERATING'"))
    op.create_table('users',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('token_version', sa.Integer(), nullable=False),
    sa.Column('failed_login_count', sa.Integer(), nullable=False),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("role in ('principal')", name=op.f('ck_users_role_valid')),
    sa.CheckConstraint('email = lower(email)', name=op.f('ck_users_email_lowercase')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email'))
    )
    op.create_table('scheduling_preferences',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('section_id', sa.Integer(), nullable=True),
    sa.Column('subject_id', sa.Integer(), nullable=True),
    sa.Column('day', sa.Integer(), nullable=True),
    sa.Column('period', sa.Integer(), nullable=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('weight', sa.Integer(), nullable=False),
    sa.CheckConstraint("kind in ('AVOID', 'PREFER')", name=op.f('ck_scheduling_preferences_kind_valid')),
    sa.CheckConstraint('day is null or day between 0 and 6', name=op.f('ck_scheduling_preferences_day_range')),
    sa.CheckConstraint('period is null or period >= 1', name=op.f('ck_scheduling_preferences_period_positive')),
    sa.CheckConstraint('weight >= 1', name=op.f('ck_scheduling_preferences_weight_positive')),
    sa.ForeignKeyConstraint(['section_id'], ['school_classes.id'], name=op.f('fk_scheduling_preferences_section_id_school_classes')),
    sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], name=op.f('fk_scheduling_preferences_subject_id_subjects')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scheduling_preferences'))
    )
    op.create_index('ix_scheduling_preferences_section_id', 'scheduling_preferences', ['section_id'], unique=False)
    op.create_index('ix_scheduling_preferences_subject_id', 'scheduling_preferences', ['subject_id'], unique=False)
    op.create_table('section_subject_requirements',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('section_id', sa.Integer(), nullable=False),
    sa.Column('subject_id', sa.Integer(), nullable=False),
    sa.Column('weekly_periods', sa.Integer(), nullable=False),
    sa.Column('double_blocks', sa.Integer(), nullable=False),
    sa.CheckConstraint('double_blocks >= 0 and 2 * double_blocks <= weekly_periods', name=op.f('ck_section_subject_requirements_double_fits_weekly')),
    sa.CheckConstraint('weekly_periods >= 1', name=op.f('ck_section_subject_requirements_weekly_positive')),
    sa.ForeignKeyConstraint(['section_id'], ['school_classes.id'], name=op.f('fk_section_subject_requirements_section_id_school_classes'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], name=op.f('fk_section_subject_requirements_subject_id_subjects')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_section_subject_requirements')),
    sa.UniqueConstraint('section_id', 'subject_id', name=op.f('uq_section_subject_requirements_section_id'))
    )
    op.create_index('ix_section_subject_requirements_subject_id', 'section_subject_requirements', ['subject_id'], unique=False)
    op.create_table('teachers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('primary_subject_id', sa.Integer(), nullable=False),
    sa.Column('max_daily_periods', sa.Integer(), nullable=False),
    sa.Column('max_weekly_periods', sa.Integer(), nullable=False),
    sa.Column('max_consecutive_periods', sa.Integer(), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.CheckConstraint('max_consecutive_periods is null or max_consecutive_periods >= 1', name=op.f('ck_teachers_consecutive_positive')),
    sa.CheckConstraint('max_daily_periods >= 0 and max_weekly_periods >= 0', name=op.f('ck_teachers_load_non_negative')),
    sa.ForeignKeyConstraint(['primary_subject_id'], ['subjects.id'], name=op.f('fk_teachers_primary_subject_id_subjects')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teachers'))
    )
    op.create_index('ix_teachers_primary_subject_id', 'teachers', ['primary_subject_id'], unique=False)
    op.create_table('teacher_section_eligibility',
    sa.Column('teacher_id', sa.Integer(), nullable=False),
    sa.Column('section_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['section_id'], ['school_classes.id'], name=op.f('fk_teacher_section_eligibility_section_id_school_classes'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['teacher_id'], ['teachers.id'], name=op.f('fk_teacher_section_eligibility_teacher_id_teachers'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('teacher_id', 'section_id', name=op.f('pk_teacher_section_eligibility'))
    )
    op.create_index('ix_teacher_section_eligibility_section_id', 'teacher_section_eligibility', ['section_id'], unique=False)
    op.create_table('teacher_unavailability',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('teacher_id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Integer(), nullable=False),
    sa.Column('period', sa.Integer(), nullable=True),
    sa.CheckConstraint('day between 0 and 6', name=op.f('ck_teacher_unavailability_day_range')),
    sa.CheckConstraint('period is null or period >= 1', name=op.f('ck_teacher_unavailability_period_positive')),
    sa.ForeignKeyConstraint(['teacher_id'], ['teachers.id'], name=op.f('fk_teacher_unavailability_teacher_id_teachers'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_teacher_unavailability')),
    sa.UniqueConstraint('teacher_id', 'day', 'period', name=op.f('uq_teacher_unavailability_teacher_id'))
    )
    op.create_index(op.f('ix_teacher_unavailability_teacher_id'), 'teacher_unavailability', ['teacher_id'], unique=False)
    op.create_index('uq_teacher_unavailability_whole_day', 'teacher_unavailability', ['teacher_id', 'day'], unique=True, postgresql_where=sa.text('period IS NULL'))
    op.create_table('timetable_entries',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('timetable_id', sa.Integer(), nullable=False),
    sa.Column('section_id', sa.Integer(), nullable=False),
    sa.Column('subject_id', sa.Integer(), nullable=False),
    sa.Column('teacher_id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Integer(), nullable=False),
    sa.Column('period', sa.Integer(), nullable=False),
    sa.Column('block_key', sa.String(length=40), nullable=True),
    sa.Column('manually_edited', sa.Boolean(), nullable=False),
    sa.CheckConstraint('day between 0 and 6', name=op.f('ck_timetable_entries_day_range')),
    sa.CheckConstraint('period >= 1', name=op.f('ck_timetable_entries_period_positive')),
    sa.ForeignKeyConstraint(['section_id'], ['school_classes.id'], name=op.f('fk_timetable_entries_section_id_school_classes')),
    sa.ForeignKeyConstraint(['subject_id'], ['subjects.id'], name=op.f('fk_timetable_entries_subject_id_subjects')),
    sa.ForeignKeyConstraint(['teacher_id'], ['teachers.id'], name=op.f('fk_timetable_entries_teacher_id_teachers')),
    sa.ForeignKeyConstraint(['timetable_id'], ['timetables.id'], name=op.f('fk_timetable_entries_timetable_id_timetables'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_timetable_entries'))
    )
    op.create_index('ix_entry_tt_section_slot', 'timetable_entries', ['timetable_id', 'section_id', 'day', 'period'], unique=False)
    op.create_index('ix_entry_tt_teacher_slot', 'timetable_entries', ['timetable_id', 'teacher_id', 'day', 'period'], unique=False)
    op.create_index('ix_timetable_entries_section_id', 'timetable_entries', ['section_id'], unique=False)
    op.create_index('ix_timetable_entries_subject_id', 'timetable_entries', ['subject_id'], unique=False)
    op.create_index('ix_timetable_entries_teacher_id', 'timetable_entries', ['teacher_id'], unique=False)



def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index('ix_timetable_entries_teacher_id', table_name='timetable_entries')
    op.drop_index('ix_timetable_entries_subject_id', table_name='timetable_entries')
    op.drop_index('ix_timetable_entries_section_id', table_name='timetable_entries')
    op.drop_index('ix_entry_tt_teacher_slot', table_name='timetable_entries')
    op.drop_index('ix_entry_tt_section_slot', table_name='timetable_entries')
    op.drop_table('timetable_entries')
    op.drop_index('uq_teacher_unavailability_whole_day', table_name='teacher_unavailability', postgresql_where=sa.text('period IS NULL'))
    op.drop_index(op.f('ix_teacher_unavailability_teacher_id'), table_name='teacher_unavailability')
    op.drop_table('teacher_unavailability')
    op.drop_index('ix_teacher_section_eligibility_section_id', table_name='teacher_section_eligibility')
    op.drop_table('teacher_section_eligibility')
    op.drop_index('ix_teachers_primary_subject_id', table_name='teachers')
    op.drop_table('teachers')
    op.drop_index('ix_section_subject_requirements_subject_id', table_name='section_subject_requirements')
    op.drop_table('section_subject_requirements')
    op.drop_index('ix_scheduling_preferences_subject_id', table_name='scheduling_preferences')
    op.drop_index('ix_scheduling_preferences_section_id', table_name='scheduling_preferences')
    op.drop_table('scheduling_preferences')
    op.drop_table('users')
    op.drop_index('uq_one_generating', table_name='timetables', postgresql_where=sa.text("status = 'GENERATING'"))
    op.drop_index('uq_one_approved', table_name='timetables', postgresql_where=sa.text("status = 'APPROVED'"))
    op.drop_index('ix_timetables_status', table_name='timetables')
    op.drop_table('timetables')
    op.drop_table('subjects')
    op.drop_table('school_settings')
    op.drop_table('school_classes')
    op.drop_table('period_slots')

