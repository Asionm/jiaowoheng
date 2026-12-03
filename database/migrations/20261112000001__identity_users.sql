CREATE SCHEMA identity;
CREATE TABLE identity.users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name varchar(100) NOT NULL,
    timezone text NOT NULL DEFAULT 'Asia/Shanghai',
    preferences jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE identity.consents (
    user_id uuid NOT NULL REFERENCES identity.users(id),
    scope text NOT NULL,
    granted_at timestamptz,
    revoked_at timestamptz,
    version integer NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, scope)
);
