-- A recording is an attachment of an ordinary planning task, not a separate feed.
CREATE TABLE integrations.recording_tasks (
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    clip_id uuid NOT NULL,
    task_id uuid NOT NULL UNIQUE REFERENCES planning.tasks(id) ON DELETE CASCADE,
    metadata jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, clip_id)
);
