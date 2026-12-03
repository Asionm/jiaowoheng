CREATE SCHEMA journal;
CREATE TABLE journal.life_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    source_module text NOT NULL,
    source_entity_id uuid NOT NULL,
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('planned','recorded','completed','estimated')),
    title varchar(200) NOT NULL,
    attachment_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (attachment_id, user_id) REFERENCES media.assets(id, user_id)
);
CREATE INDEX life_events_user_time_idx ON journal.life_events(user_id, occurred_at DESC, id DESC);
CREATE TABLE journal.reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    period_start date NOT NULL,
    period_end date NOT NULL,
    report_type text NOT NULL CHECK (report_type IN ('daily','weekly')),
    timezone text NOT NULL,
    content jsonb NOT NULL,
    generated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (period_end >= period_start),
    UNIQUE (user_id, report_type, period_start, timezone)
);
