CREATE SCHEMA health;
CREATE TABLE health.meals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    occurred_at timestamptz NOT NULL,
    items jsonb NOT NULL CHECK (jsonb_typeof(items) = 'array'),
    energy_min_kcal numeric(10,2),
    energy_max_kcal numeric(10,2),
    image_id uuid,
    source text NOT NULL DEFAULT 'manual',
    model_version text,
    estimation_source jsonb NOT NULL DEFAULT '{}'::jsonb,
    confirmed_at timestamptz NOT NULL,
    version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (image_id, user_id) REFERENCES media.assets(id, user_id),
    CHECK ((energy_min_kcal IS NULL AND energy_max_kcal IS NULL) OR
      (energy_min_kcal IS NOT NULL AND energy_max_kcal IS NOT NULL
       AND energy_min_kcal >= 0 AND energy_max_kcal >= energy_min_kcal)),
    UNIQUE (id, user_id)
);
CREATE TABLE health.exercises (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    occurred_at timestamptz NOT NULL,
    activity text NOT NULL,
    duration_minutes integer NOT NULL CHECK (duration_minutes BETWEEN 1 AND 1440),
    source text NOT NULL DEFAULT 'manual',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE health.checkins (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    occurred_at timestamptz NOT NULL,
    sleep_hours numeric(4,2) CHECK (sleep_hours BETWEEN 0 AND 24),
    stress_rating smallint CHECK (stress_rating BETWEEN 1 AND 5),
    energy_rating smallint CHECK (energy_rating BETWEEN 1 AND 5),
    source text NOT NULL DEFAULT 'self_report',
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (sleep_hours IS NOT NULL OR stress_rating IS NOT NULL OR energy_rating IS NOT NULL)
);
CREATE INDEX meals_user_time_idx ON health.meals(user_id, occurred_at DESC);
CREATE INDEX exercises_user_time_idx ON health.exercises(user_id, occurred_at DESC);
CREATE INDEX checkins_user_time_idx ON health.checkins(user_id, occurred_at DESC);
