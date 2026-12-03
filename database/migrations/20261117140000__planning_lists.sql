-- Custom to-do lists (Microsoft To Do style grouping). Deleting a list keeps
-- its tasks; they simply become ungrouped.
CREATE TABLE planning.task_lists (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    title varchar(200) NOT NULL,
    position integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT task_lists_user_title_unique UNIQUE (user_id, title),
    CONSTRAINT task_lists_title_nonempty CHECK (length(btrim(title)) > 0)
);

ALTER TABLE planning.tasks
    ADD COLUMN list_id uuid REFERENCES planning.task_lists(id) ON DELETE SET NULL;

CREATE INDEX task_lists_user_idx ON planning.task_lists(user_id, position, created_at);
