-- Microsoft To Do style planning: important flag + checklist steps.
ALTER TABLE planning.tasks
    ADD COLUMN IF NOT EXISTS important boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS planning.task_steps (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid NOT NULL REFERENCES planning.tasks(id) ON DELETE CASCADE,
    title varchar(200) NOT NULL,
    completed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (task_id, title)
);

CREATE INDEX IF NOT EXISTS task_steps_task_idx
    ON planning.task_steps(task_id, created_at);
