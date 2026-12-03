-- A cancelled session can end exactly when it started (0 elapsed minutes).
ALTER TABLE planning.focus_sessions DROP CONSTRAINT focus_sessions_check;
ALTER TABLE planning.focus_sessions
    ADD CONSTRAINT focus_sessions_check
    CHECK (end_at IS NULL OR end_at >= start_at);
