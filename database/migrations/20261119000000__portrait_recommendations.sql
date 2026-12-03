ALTER TABLE identity.users ADD COLUMN data_origin text NOT NULL DEFAULT 'user';

ALTER TABLE agent.memories
    ADD COLUMN category text NOT NULL DEFAULT 'legacy',
    ADD COLUMN feature_key text,
    ADD COLUMN source_scope text,
    ADD COLUMN evidence jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN attributes jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN weight double precision NOT NULL DEFAULT 1,
    ADD COLUMN manual boolean NOT NULL DEFAULT false,
    ADD COLUMN suppressed boolean NOT NULL DEFAULT false;

CREATE TABLE agent.list_templates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    topic text NOT NULL UNIQUE,
    title text NOT NULL,
    goal text NOT NULL,
    tasks jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE agent.template_contributions (
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    template_id uuid NOT NULL REFERENCES agent.list_templates(id),
    source_list_id uuid NOT NULL,
    completed boolean NOT NULL DEFAULT false,
    consent_version integer NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id, template_id)
);
CREATE TABLE agent.recommendation_feedback (
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    template_id uuid NOT NULL REFERENCES agent.list_templates(id),
    decision text NOT NULL CHECK (decision IN ('helpful','dismissed','less')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id, template_id)
);
CREATE TABLE agent.template_adoptions (
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    template_id uuid NOT NULL REFERENCES agent.list_templates(id),
    request_id uuid NOT NULL,
    payload_hash text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id, template_id),
    UNIQUE(user_id, request_id)
);
ALTER TABLE agent.messages ADD COLUMN context_refs jsonb NOT NULL DEFAULT '[]';

ALTER TABLE integrations.connections
    ADD COLUMN data_origin text NOT NULL DEFAULT 'user',
    ADD COLUMN paused boolean NOT NULL DEFAULT false;
CREATE TABLE integrations.signals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('voice','location')),
    content text NOT NULL,
    data_origin text NOT NULL DEFAULT 'simulated',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(id,user_id)
);
CREATE TABLE health.device_records (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    provider text NOT NULL,
    day date NOT NULL,
    steps integer NOT NULL CHECK(steps >= 0),
    sleep_hours numeric(4,2) NOT NULL CHECK(sleep_hours BETWEEN 0 AND 24),
    exercise_minutes integer NOT NULL CHECK(exercise_minutes BETWEEN 0 AND 1440),
    data_origin text NOT NULL DEFAULT 'simulated',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(user_id,provider,external_id)
);
