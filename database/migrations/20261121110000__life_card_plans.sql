CREATE TABLE integrations.life_record_plans (
    record_id uuid PRIMARY KEY REFERENCES integrations.life_records(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    list_id uuid REFERENCES planning.task_lists(id) ON DELETE SET NULL,
    task_ids uuid[] NOT NULL,
    title text NOT NULL,
    source_version integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX life_record_plans_user ON integrations.life_record_plans(user_id);
