CREATE SCHEMA agent;
CREATE TABLE agent.messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    role text NOT NULL CHECK (role IN ('user','assistant','tool')),
    content text NOT NULL,
    attachment_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (attachment_id, user_id) REFERENCES media.assets(id, user_id)
);
CREATE TABLE agent.suggestions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    trigger_key text NOT NULL,
    evidence jsonb NOT NULL,
    proposed_tools jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','approved','executing','executed','dismissed','expired','failed')),
    expires_at timestamptz NOT NULL,
    version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, user_id)
);
CREATE UNIQUE INDEX suggestions_active_trigger_idx ON agent.suggestions(user_id, trigger_key)
  WHERE status IN ('pending','approved','executing');
CREATE TABLE agent.action_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    suggestion_id uuid NOT NULL,
    user_id uuid NOT NULL,
    tool text NOT NULL,
    params jsonb NOT NULL,
    idempotency_key text NOT NULL,
    approved_at timestamptz NOT NULL,
    executed_at timestamptz,
    result jsonb,
    FOREIGN KEY (suggestion_id, user_id) REFERENCES agent.suggestions(id, user_id),
    UNIQUE (user_id, idempotency_key)
);
CREATE INDEX messages_user_time_idx ON agent.messages(user_id, created_at DESC);
