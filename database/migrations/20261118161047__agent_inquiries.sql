-- agent: inquiries; append-only migration
-- 每日主动问询：一天三个问题，时刻来自用户真实记录节奏（docs/09 §6.2 预算，§12.3 不复用建议主表）。
-- 回答是用户明确陈述，可写入真实健康自报；未回答过期即作废，不积压补发。
CREATE TABLE agent.inquiries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    local_date date NOT NULL,
    slot smallint NOT NULL CHECK (slot BETWEEN 1 AND 3),
    kind text NOT NULL,
    question text NOT NULL,
    prompt text NOT NULL CHECK (prompt IN ('choice', 'rating', 'text')),
    options jsonb NOT NULL DEFAULT '[]'::jsonb,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    planned_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'answered', 'dismissed', 'expired')),
    answer jsonb,
    answered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, local_date, slot)
);
CREATE INDEX inquiries_day_idx ON agent.inquiries (user_id, local_date, planned_at);
