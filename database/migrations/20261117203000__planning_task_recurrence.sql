-- Recurring tasks: optional cycle stored on the task itself. When a task with
-- a recurrence is completed, the API spawns the next instance (see service).
ALTER TABLE planning.tasks
    ADD COLUMN IF NOT EXISTS recurrence text NULL;

ALTER TABLE planning.tasks
    DROP CONSTRAINT IF EXISTS tasks_recurrence_check;
ALTER TABLE planning.tasks
    ADD CONSTRAINT tasks_recurrence_check
    CHECK (recurrence IN ('daily', 'weekdays', 'weekly', 'monthly'));
