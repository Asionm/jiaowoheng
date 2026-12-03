CREATE TABLE identity.credentials (
    user_id uuid PRIMARY KEY REFERENCES identity.users(id),
    username varchar(64) NOT NULL UNIQUE CHECK (username = lower(username)),
    password_hash text NOT NULL,
    failed_attempts integer NOT NULL DEFAULT 0,
    locked_until timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE identity.sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.users(id),
    csrf_hash text NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX sessions_user_idx ON identity.sessions(user_id);
CREATE INDEX sessions_expiry_idx ON identity.sessions(expires_at);
