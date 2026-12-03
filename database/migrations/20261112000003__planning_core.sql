CREATE SCHEMA planning;
CREATE TABLE planning.events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    title varchar(200) NOT NULL CHECK (length(trim(title)) > 0),
    start_at timestamptz NOT NULL,
    end_at timestamptz NOT NULL,
    fixed boolean NOT NULL DEFAULT false,
    source text NOT NULL DEFAULT 'manual',
    status text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','completed','cancelled')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (end_at > start_at),
    UNIQUE (id, user_id)
);
CREATE INDEX events_user_start_idx ON planning.events(user_id, start_at);
CREATE TABLE planning.tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    title varchar(200) NOT NULL CHECK (length(trim(title)) > 0),
    due_at timestamptz,
    estimated_minutes integer CHECK (estimated_minutes BETWEEN 1 AND 1440),
    linked_event_id uuid,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','completed','cancelled')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (linked_event_id, user_id) REFERENCES planning.events(id, user_id),
    UNIQUE (id, user_id)
);
CREATE INDEX tasks_user_created_idx ON planning.tasks(user_id, created_at DESC, id DESC);
CREATE TABLE planning.focus_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    task_id uuid,
    start_at timestamptz NOT NULL,
    end_at timestamptz,
    status text NOT NULL CHECK (status IN ('running','completed','cancelled')),
    CHECK (end_at IS NULL OR end_at > start_at),
    FOREIGN KEY (task_id, user_id) REFERENCES planning.tasks(id, user_id)
);
CREATE TABLE planning.reminders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    title varchar(200) NOT NULL,
    remind_at timestamptz NOT NULL,
    channel text NOT NULL DEFAULT 'in_app',
    enabled boolean NOT NULL DEFAULT true,
    delivered_at timestamptz
);
CREATE INDEX reminders_due_idx ON planning.reminders(remind_at) WHERE enabled AND delivered_at IS NULL;
