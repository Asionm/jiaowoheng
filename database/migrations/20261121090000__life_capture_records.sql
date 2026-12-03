CREATE TABLE integrations.life_records (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    clip_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL,
    duration_seconds double precision NOT NULL CHECK (duration_seconds > 0 AND duration_seconds <= 90),
    baseline_bpm double precision NOT NULL,
    peak_bpm double precision NOT NULL,
    transcript text NOT NULL,
    data_origin text NOT NULL CHECK (data_origin IN ('user', 'simulated')),
    review_status text NOT NULL DEFAULT 'needs_review' CHECK (review_status IN ('needs_review', 'reviewed')),
    audio_sha256 text NOT NULL,
    request_sha256 text NOT NULL,
    version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, clip_id)
);
CREATE INDEX life_records_user_time ON integrations.life_records (user_id, occurred_at DESC);
