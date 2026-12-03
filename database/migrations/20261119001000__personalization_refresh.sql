CREATE TABLE agent.personalization_refresh (
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    kind text NOT NULL,
    fingerprint text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id,kind)
);
ALTER TABLE integrations.signals ADD COLUMN shared_at timestamptz;
