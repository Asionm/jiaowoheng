CREATE SCHEMA carbon;
CREATE TABLE carbon.factors (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code text NOT NULL,
    version text NOT NULL,
    unit text NOT NULL,
    kg_co2e_per_unit numeric(16,6) NOT NULL CHECK (kg_co2e_per_unit >= 0),
    source_url text NOT NULL,
    boundary text NOT NULL,
    published_at date,
    UNIQUE (code, version)
);
CREATE TABLE carbon.activities (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES identity.users(id),
    meal_id uuid,
    occurred_at timestamptz NOT NULL,
    activity_type text NOT NULL,
    quantity numeric(12,3) NOT NULL CHECK (quantity >= 0),
    factor_id uuid REFERENCES carbon.factors(id),
    carbon_min_kg numeric(12,4) NOT NULL CHECK (carbon_min_kg >= 0),
    carbon_max_kg numeric(12,4) NOT NULL,
    boundary text NOT NULL,
    status text NOT NULL CHECK (status IN ('recorded','estimated','scenario')),
    estimation_source jsonb NOT NULL DEFAULT '{}'::jsonb,
    FOREIGN KEY (meal_id, user_id) REFERENCES health.meals(id, user_id),
    CHECK (carbon_max_kg >= carbon_min_kg)
);
CREATE INDEX carbon_user_time_idx ON carbon.activities(user_id, occurred_at DESC);
