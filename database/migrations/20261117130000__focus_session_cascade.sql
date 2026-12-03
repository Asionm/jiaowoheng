-- Focus sessions should not block task/user deletion (integration teardown
-- hit the non-cascading composite FK). Cascading keeps sessions consistent.
ALTER TABLE planning.focus_sessions
    DROP CONSTRAINT focus_sessions_task_id_user_id_fkey;
ALTER TABLE planning.focus_sessions
    ADD CONSTRAINT focus_sessions_task_id_user_id_fkey
    FOREIGN KEY (task_id, user_id)
    REFERENCES planning.tasks(id, user_id)
    ON DELETE CASCADE;
