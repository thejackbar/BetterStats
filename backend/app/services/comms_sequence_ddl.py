"""The DDL behind BetterComms Campaigns (migration 418), in ONE place.

Alembic and ``main.py``'s lifespan both run ``STATEMENTS``, so the two copies cannot drift. The
lifespan re-runs the list on every boot, so every statement is idempotent.

A "Campaign" in the UI is an automated sequence. The word ``campaign`` is already taken in the
code: ``comms_campaigns`` is a single email send (the Emails screen). The automated thing is
therefore ``comms_sequences`` everywhere below the UI.

  comms_sequences            the campaign: entry segment, recipient rule, schedule, goal, steps
  comms_sequence_baseline    clubs that already qualified when "enrol only from now on" was chosen
  comms_sequence_enrolments  one club (or one club-less contact) going through one campaign
  comms_sequence_events      the audit trail: qualified, sent, skipped, cancelled, goal reached

``steps`` is a JSONB list on the sequence, not a table: a step has no life of its own, it is
edited together with its siblings, and every report keys off the step's position and the
template it resolved to, both of which the event row records.

Nothing here has a foreign key to ``comms_segments`` or ``comms_templates``. A segment or a
template deleted while a campaign uses it must not cascade into the history of who was
emailed, and the engine treats a missing one as "do not send" rather than as "everyone".
"""

STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS comms_sequences (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        description TEXT,
        goal_kind TEXT NOT NULL DEFAULT 'none',
        goal_label TEXT,
        goal_segment_id UUID,
        entry_segment_id UUID,
        recipient_mode TEXT NOT NULL DEFAULT 'primary_admin',
        recipient_roles JSONB NOT NULL DEFAULT '[]',
        schedule_mode TEXT NOT NULL DEFAULT 'rolling',
        recurrence JSONB NOT NULL DEFAULT '{}',
        send_time TEXT NOT NULL DEFAULT '09:00',
        timezone TEXT NOT NULL DEFAULT 'Australia/Perth',
        steps JSONB NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'draft',
        include_existing BOOLEAN NOT NULL DEFAULT TRUE,
        activated_at TIMESTAMPTZ,
        activated_by UUID REFERENCES users(id) ON DELETE SET NULL,
        ended_at TIMESTAMPTZ,
        ended_by UUID REFERENCES users(id) ON DELETE SET NULL,
        last_cycle TEXT,
        last_scan_at TIMESTAMPTZ,
        last_run_at TIMESTAMPTZ,
        last_run_note TEXT,
        created_by UUID REFERENCES users(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_comms_sequence_org_name UNIQUE (organisation_id, name)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_comms_sequences_org ON comms_sequences(organisation_id, status)",
    """
    CREATE TABLE IF NOT EXISTS comms_sequence_baseline (
        sequence_id UUID NOT NULL REFERENCES comms_sequences(id) ON DELETE CASCADE,
        unit_key TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (sequence_id, unit_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS comms_sequence_enrolments (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        sequence_id UUID NOT NULL REFERENCES comms_sequences(id) ON DELETE CASCADE,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        unit_key TEXT NOT NULL,
        cycle TEXT NOT NULL DEFAULT '',
        marketing_club_id UUID REFERENCES marketing_clubs(id) ON DELETE SET NULL,
        anchor_contact_id UUID REFERENCES comms_contacts(id) ON DELETE SET NULL,
        label TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active',
        enrolled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        entry_criteria JSONB NOT NULL DEFAULT '{}',
        next_step INTEGER NOT NULL DEFAULT 0,
        next_due_at TIMESTAMPTZ,
        last_step_at TIMESTAMPTZ,
        last_sent_at TIMESTAMPTZ,
        hold_reason TEXT,
        ended_at TIMESTAMPTZ,
        end_reason TEXT,
        CONSTRAINT uq_comms_sequence_enrolment UNIQUE (sequence_id, unit_key, cycle)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_comms_seq_enrol_seq_status ON comms_sequence_enrolments(sequence_id, status)",
    "CREATE INDEX IF NOT EXISTS ix_comms_seq_enrol_club ON comms_sequence_enrolments(marketing_club_id)",
    """
    CREATE TABLE IF NOT EXISTS comms_sequence_events (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        sequence_id UUID NOT NULL REFERENCES comms_sequences(id) ON DELETE CASCADE,
        enrolment_id UUID NOT NULL REFERENCES comms_sequence_enrolments(id) ON DELETE CASCADE,
        organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
        step INTEGER,
        step_name TEXT,
        event_type TEXT NOT NULL,
        contact_id UUID REFERENCES comms_contacts(id) ON DELETE SET NULL,
        email TEXT,
        contact_name TEXT,
        template_id UUID,
        template_name TEXT,
        reason TEXT,
        criteria JSONB NOT NULL DEFAULT '{}',
        recipient_id UUID,
        campaign_id UUID,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    )
    """,
    # The default zone is Perth. CREATE TABLE IF NOT EXISTS leaves an existing column's default
    # alone, so say it again; this changes the default for NEW rows only, never a stored one.
    "ALTER TABLE comms_sequences ALTER COLUMN timezone SET DEFAULT 'Australia/Perth'",
    "CREATE INDEX IF NOT EXISTS ix_comms_seq_events_enrol ON comms_sequence_events(enrolment_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_comms_seq_events_seq ON comms_sequence_events(sequence_id, event_type)",
    "CREATE INDEX IF NOT EXISTS ix_comms_seq_events_contact ON comms_sequence_events(contact_id)",
]

DOWNGRADE: list[str] = [
    "DROP TABLE IF EXISTS comms_sequence_events",
    "DROP TABLE IF EXISTS comms_sequence_enrolments",
    "DROP TABLE IF EXISTS comms_sequence_baseline",
    "DROP TABLE IF EXISTS comms_sequences",
]
