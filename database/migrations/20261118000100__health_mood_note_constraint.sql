ALTER TABLE health.checkins DROP CONSTRAINT checkins_check;
ALTER TABLE health.checkins ADD CONSTRAINT checkins_has_self_report CHECK (
    sleep_hours IS NOT NULL OR stress_rating IS NOT NULL OR energy_rating IS NOT NULL
    OR length(trim(coalesce(mood_note,''))) > 0
);
