-- Deleting a user removes their focus sessions as well.
ALTER TABLE planning.focus_sessions DROP CONSTRAINT focus_sessions_user_id_fkey;
ALTER TABLE planning.focus_sessions
    ADD CONSTRAINT focus_sessions_user_id_fkey
    FOREIGN KEY (user_id) REFERENCES identity.users(id)
    ON DELETE CASCADE;
