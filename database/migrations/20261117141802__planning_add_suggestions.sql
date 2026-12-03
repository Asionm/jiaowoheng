-- planning: add_suggestions; append-only migration
-- 待办主动建议（第一期：到期任务准备，见 docs/09-proactive-suggestions.md 场景目录）。
-- 同一任务同一事实只保留一条记录（忽略/稍后后不换措辞复活）。
CREATE TABLE planning.suggestions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    task_id uuid NOT NULL REFERENCES planning.tasks(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('due_today', 'overdue')),
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'dismissed', 'postponed', 'acted')),
    show_after timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, task_id, kind)
);
CREATE INDEX suggestions_active_idx
    ON planning.suggestions (user_id, status, show_after);
