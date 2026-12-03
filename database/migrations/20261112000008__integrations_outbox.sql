CREATE SCHEMA integrations;
CREATE TABLE integrations.connections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    provider text NOT NULL,
    status text NOT NULL CHECK (status IN ('connected','revoked','error')),
    credential_ref text,
    last_synced_at timestamptz,
    UNIQUE (user_id, provider)
);
CREATE TABLE platform.outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type text NOT NULL,
    aggregate_id uuid NOT NULL,
    payload jsonb NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    available_at timestamptz NOT NULL DEFAULT now(),
    attempts integer NOT NULL DEFAULT 0,
    processed_at timestamptz,
    last_error text
);
CREATE INDEX outbox_pending_idx ON platform.outbox(available_at) WHERE processed_at IS NULL;
